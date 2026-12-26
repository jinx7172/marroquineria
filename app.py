import os
import json
import datetime
import secrets
import requests
import re
from flask import Flask, render_template, request, redirect, url_for, session, Response
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'clave_super_secreta_marcani_2024')

# --- CONFIGURACIÓN ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, 'data')

if os.environ.get('RENDER'):
    UPLOAD_FOLDER = '/tmp/uploads_marcani'
else:
    UPLOAD_FOLDER = os.path.join(BASE_DIR, 'static', 'uploads')

ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['PERMANENT_SESSION_LIFETIME'] = datetime.timedelta(days=30)

# --- CONFIGURACIÓN DE GITHUB ---
GITHUB_TOKEN = os.environ.get('GITHUB_TOKEN', None)
GIST_ID = os.environ.get('GIST_ID', None)
GIST_FILENAME = 'marcani_db.json'

# --- CREDENCIALES POR DEFECTO DEL ADMIN ---
ADMIN_USERNAME_DEFAULT = 'admin'
ADMIN_PASSWORD_DEFAULT = 'Carlos_71724444'

# --- FUNCIONES DE VALIDACIÓN ---
def validar_nombre(nombre):
    return bool(re.fullmatch(r"^[a-zA-ZáéíóúÁÉÍÓÚñÑ\s]+$", nombre))

def validar_telefono(telefono):
    if not telefono: return True
    return bool(re.fullmatch(r"^[\d\s\+\-]+$", telefono))

def validar_email(email):
    if not email: return True
    return email.endswith('@gmail.com')

# --- SISTEMA DE CONVERSIÓN INTELIGENTE DE UNIDADES ---
def obtener_cantidad_en_unidad_base(cantidad, unidad_dada, unidad_inventario):
    cantidad = float(cantidad)
    a_base = {
        'm': 1.0, 'cm': 0.01, 'mm': 0.001,
        'kg': 1.0, 'g': 0.001,
        'l': 1.0, 'ml': 0.001,
        'u': 1.0, 'p': 1.0, 'pies': 0.3048, 'yardas': 0.9144, 'rollos': 1.0
    }
    if unidad_dada not in a_base or unidad_inventario not in a_base:
        return cantidad 
    cant_en_base = cantidad * a_base[unidad_dada]
    cant_final = cant_en_base / a_base[unidad_inventario]
    return cant_final

# --- FUNCIONES DE SINCRO DE DATOS ---
def _get_github_headers():
    return {
        "Authorization": f"token {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json"
    }

def find_existing_gist_id():
    global GIST_ID, GITHUB_TOKEN
    if not GITHUB_TOKEN:
        GITHUB_TOKEN = os.environ.get('GITHUB_TOKEN', None)
    if not GITHUB_TOKEN:
        return None
    if GIST_ID:
        return GIST_ID
    token_path = os.path.join(DATA_DIR, 'github_config.json')
    if os.path.exists(token_path):
        try:
            with open(token_path, 'r', encoding='utf-8') as f:
                config = json.load(f)
                if config.get('gist_id'):
                    GIST_ID = config['gist_id']
                    return GIST_ID
        except Exception as e:
            print(f"[GitHub Sync] Error leyendo github_config.json: {e}", flush=True)
    try:
        resp = requests.get("https://api.github.com/gists?per_page=100", headers=_get_github_headers(), timeout=10)
        if resp.status_code == 200:
            for g in resp.json():
                if GIST_FILENAME in (g.get('files') or {}):
                    GIST_ID = g['id']
                    try:
                        os.makedirs(DATA_DIR, exist_ok=True)
                        with open(token_path, 'w', encoding='utf-8') as f:
                            json.dump({'gist_id': GIST_ID}, f)
                    except Exception:
                        pass
                    return GIST_ID
        else:
            print(f"[GitHub Sync] No se pudo listar gists (HTTP {resp.status_code}): {resp.text[:200]}", flush=True)
    except Exception as e:
        print(f"[GitHub Sync] Error buscando Gist existente: {e}", flush=True)
    return None

def sync_from_github():
    global GIST_ID, GITHUB_TOKEN
    if not GITHUB_TOKEN:
        GITHUB_TOKEN = os.environ.get('GITHUB_TOKEN', None)
    if not GITHUB_TOKEN:
        return False
    gist_id = find_existing_gist_id()
    if not gist_id:
        return False
    try:
        url = f"https://api.github.com/gists/{gist_id}"
        response = requests.get(url, headers=_get_github_headers(), timeout=10)
        if response.status_code == 200:
            gist_data = response.json()
            files = gist_data.get('files', {})
            if GIST_FILENAME in files:
                file_info = files[GIST_FILENAME]
                if not file_info.get('truncated') and file_info.get('content'):
                    contenido = json.loads(file_info['content'])
                else:
                    raw_response = requests.get(file_info['raw_url'], headers=_get_github_headers(), timeout=10)
                    if raw_response.status_code != 200:
                        return False
                    contenido = raw_response.json()
                os.makedirs(DATA_DIR, exist_ok=True)
                for tabla, datos in contenido.items():
                    filepath = os.path.join(DATA_DIR, f"{tabla}.json")
                    with open(filepath, 'w', encoding='utf-8') as f:
                        json.dump(datos, f, indent=4, ensure_ascii=False)
                print(f"[GitHub Sync] Datos restaurados desde Gist {gist_id}.", flush=True)
                return True
        else:
            print(f"[GitHub Sync] Error leyendo Gist {gist_id} (HTTP {response.status_code}).", flush=True)
    except Exception as e:
        print(f"[GitHub Sync] Error en sync_from_github: {e}", flush=True)
    return False

def sync_to_github():
    global GIST_ID, GITHUB_TOKEN
    if not GITHUB_TOKEN:
        GITHUB_TOKEN = os.environ.get('GITHUB_TOKEN', None)
    if not GITHUB_TOKEN:
        print("[GitHub Sync] GITHUB_TOKEN no configurado; cambios solo locales.", flush=True)
        return False
    gist_id = find_existing_gist_id()
    all_data = {}
    json_files = ['clientes', 'productos', 'empleados', 'proveedores', 'inventario', 'ventas', 'usuarios', 'registro_actividad']
    for tabla in json_files:
        filepath = os.path.join(DATA_DIR, f"{tabla}.json")
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                all_data[tabla] = json.load(f)
        except Exception:
            all_data[tabla] = []
    try:
        headers = _get_github_headers()
        payload = {"files": {GIST_FILENAME: {"content": json.dumps(all_data, indent=4, ensure_ascii=False)}}}
        if gist_id:
            url = f"https://api.github.com/gists/{gist_id}"
            resp = requests.patch(url, headers=headers, json=payload, timeout=10)
            if resp.status_code != 200:
                print(f"[GitHub Sync] Error actualizando Gist {gist_id} (HTTP {resp.status_code}): {resp.text[:200]}", flush=True)
                return False
        else:
            payload["public"] = False
            payload["description"] = "Marcani DB Sync"
            url = "https://api.github.com/gists"
            resp = requests.post(url, headers=headers, json=payload, timeout=10)
            if resp.status_code == 201:
                GIST_ID = resp.json()['id']
                token_path = os.path.join(DATA_DIR, 'github_config.json')
                with open(token_path, 'w', encoding='utf-8') as f:
                    json.dump({'gist_id': GIST_ID}, f)
            else:
                print(f"[GitHub Sync] Error creando Gist (HTTP {resp.status_code}): {resp.text[:200]}", flush=True)
                return False
        return True
    except Exception as e:
        print(f"[GitHub Sync] Error en sync_to_github: {e}", flush=True)
        return False

# --- FUNCIONES DE BASE DE DATOS ---
def load_data(filename):
    local_path = os.path.join(DATA_DIR, filename)
    if not os.path.exists(local_path): sync_from_github()
    if not os.path.exists(local_path): return []
    try:
        with open(local_path, 'r', encoding='utf-8') as f:
            contenido = f.read().strip()
            if not contenido: return []
            return json.loads(contenido)
    except: return []

def save_data(filename, data):
    local_path = os.path.join(DATA_DIR, filename)
    try:
        os.makedirs(os.path.dirname(local_path), exist_ok=True)
        with open(local_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
    except: pass
    sync_to_github()
    return True

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def login_required(f):
    def wrap(*args, **kwargs):
        if 'user_id' not in session: return redirect(url_for('login'))
        return f(*args, **kwargs)
    wrap.__name__ = f.__name__
    return wrap

def registrar_actividad(accion, detalles, categoria):
    logs = load_data('registro_actividad.json')
    nuevo_log = {
        'id': len(logs) + 1,
        'fecha': datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        'usuario': session.get('user_name', 'Admin'),
        'accion': accion,
        'detalles': detalles,
        'categoria': categoria 
    }
    logs.insert(0, nuevo_log)
    save_data('registro_actividad.json', logs)

# --- ASEGURAR ADMIN ÚNICO ---
def sync_from_github()
ensure_admin_exists():
    usuarios = load_data('usuarios.json')
    if not usuarios:
        admin = {
            'id_usuario': 1, 'nombre': 'Administrador', 'username': ADMIN_USERNAME_DEFAULT,
            'email': 'admin@marcani.local', 'password_hash': generate_password_hash(ADMIN_PASSWORD_DEFAULT)
        }
        save_data('usuarios.json', [admin])

sync_from_github()
ensure_admin_exists()

# --- RUTAS DE AUTENTICACIÓN ---
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        remember_me = request.form.get('remember_me')
        if not username or not password:
            return render_template('auth/login.html', error="Completa todos los campos.")
        usuarios = load_data('usuarios.json')
        user = next((u for u in usuarios if u['username'] == username), None)
        if not user or not check_password_hash(user['password_hash'], password):
            return render_template('auth/login.html', error="Usuario o contraseña incorrectos.")
        session['user_id'] = user['id_usuario']
        session['user_name'] = user['nombre']
        if remember_me: session.permanent = True
        return redirect(url_for('home'))
    return render_template('auth/login.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/configuracion', methods=['GET', 'POST'])
@login_required
def configuracion_view():
    usuarios = load_data('usuarios.json')
    if not usuarios:
        sync_from_github()
ensure_admin_exists()
        usuarios = load_data('usuarios.json')
    admin = usuarios[0]

    if request.method == 'POST':
        accion = request.form.get('accion')
        if accion == 'cambiar_usuario':
            nuevo_nombre = request.form.get('nombre', '').strip()
            nuevo_username = request.form.get('username', '').strip()
            nuevo_email = request.form.get('email', '').strip()
            if not nuevo_nombre or not validar_nombre(nuevo_nombre) or not nuevo_username or (nuevo_email and not validar_email(nuevo_email)):
                return render_template('configuracion.html', admin=admin, error="Datos inválidos.")
            admin['nombre'], admin['username'] = nuevo_nombre, nuevo_username
            if nuevo_email: admin['email'] = nuevo_email
            usuarios[0] = admin
            save_data('usuarios.json', usuarios)
            session['user_name'] = admin['nombre']
            return render_template('configuracion.html', admin=admin, success="Datos actualizados.")
        if accion == 'cambiar_password':
            actual = request.form.get('password_actual', '')
            nueva = request.form.get('password_nueva', '')
            confirmar = request.form.get('password_confirmar', '')
            if not check_password_hash(admin['password_hash'], actual) or nueva != confirmar or len(nueva) < 8:
                return render_template('configuracion.html', admin=admin, error="Error en contraseñas.")
            admin['password_hash'] = generate_password_hash(nueva)
            usuarios[0] = admin
            save_data('usuarios.json', usuarios)
            return render_template('configuracion.html', admin=admin, success="Contraseña actualizada.")
    return render_template('configuracion.html', admin=admin)

@app.route('/')
@login_required
def home():
    offset_semanas = request.args.get('semana', default=0, type=int)
    clientes = load_data('clientes.json')
    ventas = load_data('ventas.json')
    total_clientes = len(clientes)
    total_ventas_general = sum(v.get('total', 0) for v in ventas)
    hoy = datetime.date.today().isoformat()
    ganancias_hoy = sum(v.get('total', 0) for v in ventas if v.get('fecha') == hoy)
    productos_vendidos_hoy = sum(v.get('cantidad', 0) for v in ventas if v.get('fecha') == hoy)
    hoy_date = datetime.date.today()
    year, week_num, _ = hoy_date.isocalendar()
    fecha_lunes = datetime.date.fromisocalendar(year, week_num + offset_semanas, 1)
    nombres_dias = ['Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom']
    dias_semana, ganancias_semana_data, productos_semana_data = [], [], []
    
    for i in range(0, 7):
        fecha_str = (fecha_lunes + datetime.timedelta(days=i)).isoformat()
        dias_semana.append(f"{nombres_dias[i]} {(fecha_lunes + datetime.timedelta(days=i)).day}")
        ganancias_semana_data.append(sum(v.get('total', 0) for v in ventas if v.get('fecha') == fecha_str))
        productos_semana_data.append(sum(v.get('cantidad', 0) for v in ventas if v.get('fecha') == fecha_str))
    
    return render_template('home.html', total_clientes=total_clientes, total_ventas=total_ventas_general, ganancias_hoy=ganancias_hoy, productos_vendidos_hoy=productos_vendidos_hoy, ganancias_semana=sum(ganancias_semana_data), productos_vendidos_semana=sum(productos_semana_data), dias_semana=dias_semana, ganancias_semana_data=ganancias_semana_data, productos_semana_data=productos_semana_data, offset_actual=offset_semanas)

@app.route('/clientes', methods=['GET', 'POST'])
@login_required
def clientes_view():
    clientes = load_data('clientes.json')
    productos = load_data('productos.json')
    inventario = load_data('inventario.json')
    empleados = load_data('empleados.json')
    inv_dict = {str(i['id_inventario']): {'unidad': i.get('unidad_medida', 'u'), 'nombre': i['material']} for i in inventario}
    
    if request.method == 'POST':
        accion = request.form.get('accion')
        if accion == 'eliminar':
            try:
                cliente_id = int(request.form.get('cliente_id'))
                clientes = [c for c in clientes if c['id_cliente'] != cliente_id]
                save_data('clientes.json', clientes)
                return redirect(url_for('clientes_view'))
            except: pass
        if accion == 'asignar_productos':
            try:
                cliente_id = int(request.form.get('cliente_id'))
                productos_asignados = [int(pid) for pid in request.form.getlist('productos_asignados[]')]
                for c in clientes:
                    if c['id_cliente'] == cliente_id:
                        c['productos_asignados'] = productos_asignados
                        break
                save_data('clientes.json', clientes)
                return redirect(url_for('clientes_view'))
            except: pass
        
        nombre = request.form.get('nombre', '').strip()
        telefono = request.form.get('telefono', '').strip()
        email = request.form.get('email', '').strip()
        if not nombre or not validar_nombre(nombre) or not validar_telefono(telefono) or not validar_email(email):
            return render_template('clientes.html', clientes=clientes, productos=productos, inv_dict=inv_dict, empleados=empleados, error="Datos inválidos.")
        clientes.append({'id_cliente': len(clientes) + 1, 'nombre': nombre, 'telefono': telefono, 'email': email, 'productos_asignados': []})
        save_data('clientes.json', clientes)
        return redirect(url_for('clientes_view'))
    return render_template('clientes.html', clientes=clientes, productos=productos, inv_dict=inv_dict, empleados=empleados, error=None)

@app.route('/empleados', methods=['GET', 'POST'])
@login_required
def empleados_view():
    empleados = load_data('empleados.json')
    productos = load_data('productos.json')
    if request.method == 'POST':
        accion = request.form.get('accion')
        if accion == 'eliminar':
            try:
                empleado_id = int(request.form.get('empleado_id'))
                empleados = [e for e in empleados if e['id_empleado'] != empleado_id]
                save_data('empleados.json', empleados)
                return redirect(url_for('empleados_view'))
            except: pass
        if accion == 'asignar_trabajo':
            try:
                empleado_id = int(request.form.get('empleado_id'))
                id_producto = int(request.form.get('id_producto'))
                cantidad = int(request.form.get('cantidad', 0))
                if cantidad <= 0: raise ValueError("Cantidad inválida")
                prod = next((p for p in productos if p['id_producto'] == id_producto), None)
                if not prod: raise ValueError("Producto no encontrado")
                pago_unitario = float(prod.get('pago_costura', 0) or 0)
                pago_total = round(pago_unitario * cantidad, 2)
                for e in empleados:
                    if e['id_empleado'] == empleado_id:
                        trabajos = e.get('trabajos_asignados', [])
                        nuevo_id = max([t.get('id_trabajo', 0) for t in trabajos], default=0) + 1
                        trabajos.append({
                            'id_trabajo': nuevo_id,
                            'id_producto': id_producto,
                            'nombre_producto': prod['nombre_producto'],
                            'cantidad': cantidad,
                            'pago_unitario': pago_unitario,
                            'pago_total': pago_total,
                            'fecha': datetime.date.today().isoformat()
                        })
                        e['trabajos_asignados'] = trabajos
                        registrar_actividad("Trabajo Asignado", f"Se asignó {cantidad} uds de '{prod['nombre_producto']}' a {e['nombre']} (Pago: ${pago_total}).", "empleados")
                        break
                save_data('empleados.json', empleados)
                return redirect(url_for('empleados_view'))
            except Exception as ex:
                return render_template('empleados.html', empleados=empleados, productos=productos, error=f"Error al asignar trabajo: {str(ex)}")
        if accion == 'eliminar_trabajo':
            try:
                empleado_id = int(request.form.get('empleado_id'))
                id_trabajo = int(request.form.get('id_trabajo'))
                for e in empleados:
                    if e['id_empleado'] == empleado_id:
                        e['trabajos_asignados'] = [t for t in e.get('trabajos_asignados', []) if t.get('id_trabajo') != id_trabajo]
                        break
                save_data('empleados.json', empleados)
                return redirect(url_for('empleados_view'))
            except: pass
        nombre = request.form.get('nombre', '').strip()
        if not nombre or not validar_nombre(nombre):
            return render_template('empleados.html', empleados=empleados, productos=productos, error="Datos inválidos.")
        empleados.append({'id_empleado': len(empleados) + 1, 'nombre': nombre, 'cargo': request.form.get('cargo', ''), 'telefono': request.form.get('telefono', '').strip(), 'trabajos_asignados': []})
        save_data('empleados.json', empleados)
        return redirect(url_for('empleados_view'))
    return render_template('empleados.html', empleados=empleados, productos=productos, error=None)

@app.route('/proveedores', methods=['GET', 'POST'])
@login_required
def proveedores_view():
    proveedores = load_data('proveedores.json')
    if request.method == 'POST':
        accion = request.form.get('accion')
        if accion == 'eliminar':
            try:
                proveedor_id = int(request.form.get('proveedor_id'))
                proveedores = [p for p in proveedores if p['id_proveedor'] != proveedor_id]
                save_data('proveedores.json', proveedores)
                return redirect(url_for('proveedores_view'))
            except: pass
        nombre_empresa = request.form.get('nombre_empresa', '').strip()
        if not nombre_empresa: return render_template('proveedores.html', proveedores=proveedores, error="Nombre obligatorio")
        if accion == 'editar':
            try:
                proveedor_id = int(request.form.get('proveedor_id'))
                for p in proveedores:
                    if p['id_proveedor'] == proveedor_id:
                        p['nombre_empresa'], p['que_provee'] = nombre_empresa, request.form.get('que_provee', '')
                        p['telefono'], p['email'] = request.form.get('telefono', ''), request.form.get('email', '')
                        break
                save_data('proveedores.json', proveedores)
                return redirect(url_for('proveedores_view'))
            except: pass
        else:
            proveedores.append({'id_proveedor': len(proveedores) + 1, 'nombre_empresa': nombre_empresa, 'que_provee': request.form.get('que_provee', ''), 'telefono': request.form.get('telefono', ''), 'email': request.form.get('email', '')})
            save_data('proveedores.json', proveedores)
            return redirect(url_for('proveedores_view'))
    return render_template('proveedores.html', proveedores=proveedores, error=None)

@app.route('/productos', methods=['GET', 'POST'])
@login_required
def productos_view():
    productos = load_data('productos.json')
    inventario = load_data('inventario.json')
    empleados = load_data('empleados.json')
    
    # Creamos el diccionario seguro para JS
    inv_dict = {str(i['id_inventario']): {'unidad': i.get('unidad_medida', 'u'), 'nombre': i['material']} for i in inventario}
    
    if request.method == 'POST':
        accion = request.form.get('accion')
        
        if accion == 'aumentar_stock':
            try:
                producto_id = int(request.form.get('producto_id'))
                cantidad_aumentar = int(request.form.get('cantidad_aumentar', 0))
                if cantidad_aumentar <= 0: raise ValueError
                prod_actual = next((p for p in productos if p['id_producto'] == producto_id), None)
                if not prod_actual: raise ValueError

                receta = prod_actual.get('materiales', [])
                materiales_gastados_msg = []
                
                for item in receta:
                    mat_id = int(item['id_material'])
                    cant_receta = float(item['cantidad'])
                    unidad_receta = item.get('unidad', 'u')
                    inv_item = next((i for i in inventario if int(i['id_inventario']) == mat_id), None)
                    if not inv_item: raise ValueError(f"Material ID {mat_id} no existe.")
                    
                    cant_total_necesaria = cant_receta * cantidad_aumentar
                    cant_a_descontar = obtener_cantidad_en_unidad_base(cant_total_necesaria, unidad_receta, inv_item.get('unidad_medida', 'u'))
                    
                    if float(inv_item['cantidad']) < cant_a_descontar:
                        raise ValueError(f"Falta '{inv_item['material']}'. Necesitas {round(cant_a_descontar, 2)} y tienes {inv_item['cantidad']}.")

                for item in receta:
                    mat_id = int(item['id_material'])
                    cant_receta = float(item['cantidad'])
                    unidad_receta = item.get('unidad', 'u')
                    
                    inv_item = next((i for i in inventario if int(i['id_inventario']) == mat_id), None)
                    cant_a_descontar = obtener_cantidad_en_unidad_base(cant_receta * cantidad_aumentar, unidad_receta, inv_item.get('unidad_medida', 'u'))
                    
                    inv_item['cantidad'] = round(float(inv_item['cantidad']) - cant_a_descontar, 4)
                    materiales_gastados_msg.append(f"{round(cant_a_descontar, 2)} {inv_item.get('unidad_medida', 'u')} de {inv_item['material']}")
                
                save_data('inventario.json', inventario)
                
                if 'stock' not in prod_actual: prod_actual['stock'] = 0
                prod_actual['stock'] += cantidad_aumentar
                save_data('productos.json', productos)
                
                detalle_final = f"Fabricación de {cantidad_aumentar} uds de '{prod_actual['nombre_producto']}'. Se gastó: " + ", ".join(materiales_gastados_msg)
                registrar_actividad("Fabricación", detalle_final, "materiales")
                
                return redirect(url_for('productos_view'))
            except Exception as e:
                return render_template('productos.html', productos=productos, inventario=inventario, inv_dict=inv_dict, error=f"Error: {str(e)}")

        if accion == 'eliminar':
            try:
                producto_id = int(request.form.get('producto_id'))
                productos = [p for p in productos if p['id_producto'] != producto_id]
                save_data('productos.json', productos)
                return redirect(url_for('productos_view'))
            except: pass

        nombre_producto = request.form.get('nombre_producto', '').strip()
        try:
            precio = float(request.form.get('precio', '0'))
            if precio <= 0: raise ValueError
        except:
            return render_template('productos.html', productos=productos, inventario=inventario, inv_dict=inv_dict, error="Precio inválido")

        try:
            pago_costura = float(request.form.get('pago_costura', '0') or '0')
            if pago_costura < 0: raise ValueError
        except:
            return render_template('productos.html', productos=productos, inventario=inventario, inv_dict=inv_dict, error="Pago por costura inválido")
        
        imagen_url = ""
        if 'imagen_file' in request.files:
            file = request.files['imagen_file']
            if file and file.filename != '' and allowed_file(file.filename):
                filename = secure_filename(file.filename)
                unique_name = secrets.token_hex(8) + "_" + filename
                file.save(os.path.join(app.config['UPLOAD_FOLDER'], unique_name))
                imagen_url = url_for('static', filename='uploads/' + unique_name)
        if not imagen_url: imagen_url = request.form.get('imagen_url', '').strip()

        materiales_seleccionados = []
        mat_ids = request.form.getlist('material_id[]')
        mat_cants = request.form.getlist('material_cantidad[]')
        mat_unidades = request.form.getlist('material_unidad[]')
        
        for i in range(len(mat_ids)):
            if mat_ids[i] and mat_cants[i]:
                try:
                    materiales_seleccionados.append({
                        'id_material': int(mat_ids[i]),
                        'cantidad': float(mat_cants[i]),
                        'unidad': mat_unidades[i] if i < len(mat_unidades) else 'u'
                    })
                except ValueError: pass

        if accion == 'editar':
            try:
                producto_id = int(request.form.get('producto_id'))
                for p in productos:
                    if p['id_producto'] == producto_id:
                        p['nombre_producto'], p['precio'] = nombre_producto, precio
                        p['pago_costura'] = pago_costura
                        if imagen_url: p['imagen'] = imagen_url
                        if 'mostrar_como_nuevo' in request.form:
                            p['mostrar_como_nuevo'] = True
                        if mat_ids:
                            p['materiales'] = materiales_seleccionados
                        break
                save_data('productos.json', productos)
                return redirect(url_for('productos_view'))
            except: pass
        else:
            data = load_data('productos.json')
            data.append({
                'id_producto': len(data) + 1, 'nombre_producto': nombre_producto, 'precio': precio,
                'pago_costura': pago_costura,
                'imagen': imagen_url, 'mostrar_como_nuevo': 'mostrar_como_nuevo' in request.form,
                'materiales': materiales_seleccionados, 'stock': int(request.form.get('stock', 0) or 0)
            })
            save_data('productos.json', data)
            registrar_actividad("Producto Nuevo", f"Se creó el producto '{nombre_producto}'.", "productos")
            return redirect(url_for('productos_view'))
            
    return render_template('productos.html', productos=productos, inventario=inventario, inv_dict=inv_dict, empleados=empleados, error=None)

@app.route('/inventario', methods=['GET', 'POST'])
@login_required
def inventario_view():
    inventario = load_data('inventario.json')
    proveedores = load_data('proveedores.json')
    
    if request.method == 'POST':
        accion = request.form.get('accion')
        
        if accion == 'sumar_stock':
            try:
                inventario_id = int(request.form.get('inventario_id'))
                cantidad_a_sumar = float(request.form.get('cantidad_sumar', 0))
                if cantidad_a_sumar <= 0: raise ValueError
                
                for item in inventario:
                    if item['id_inventario'] == inventario_id:
                        item['cantidad'] = float(item['cantidad']) + cantidad_a_sumar
                        nombre_mat = item['material']
                        unidad = item.get('unidad_medida', 'u')
                        break
                
                save_data('inventario.json', inventario)
                registrar_actividad("Inventario", f"Se sumaron {cantidad_a_sumar} {unidad} a '{nombre_mat}'.", "materiales")
                return redirect(url_for('inventario_view'))
            except: pass

        if accion == 'eliminar':
            try:
                inventario_id = int(request.form.get('inventario_id'))
                inventario = [i for i in inventario if i['id_inventario'] != inventario_id]
                save_data('inventario.json', inventario)
                return redirect(url_for('inventario_view'))
            except: pass
        
        if accion == 'editar':
            try:
                inventario_id = int(request.form.get('inventario_id'))
                for item in inventario:
                    if item['id_inventario'] == inventario_id:
                        item['cantidad'] = float(request.form.get('cantidad', '0'))
                        item['material'] = request.form.get('material', item['material'])
                        item['unidad_medida'] = request.form.get('unidad_medida', item['unidad_medida'])
                        break
                save_data('inventario.json', inventario)
                return redirect(url_for('inventario_view'))
            except: pass
        
        material = request.form.get('material', '').strip()
        cantidad = float(request.form.get('cantidad', '0'))
        proveedor = request.form.get('proveedor', '').strip()
        unidad_medida = request.form.get('unidad_medida', '').strip()
        
        if not material or not proveedor or not unidad_medida or cantidad < 0:
            return render_template('inventario.html', inventario=inventario, proveedores=proveedores, error="Datos inválidos")
        
        inventario.append({
            'id_inventario': len(inventario) + 1, 'material': material, 'cantidad': cantidad,
            'unidad_medida': unidad_medida, 'proveedor': proveedor
        })
        save_data('inventario.json', inventario)
        registrar_actividad("Inventario", f"Se registró nuevo material '{material}' con {cantidad} {unidad_medida}.", "materiales")
        return redirect(url_for('inventario_view'))
    
    return render_template('inventario.html', inventario=inventario, proveedores=proveedores, error=None)

@app.route('/catalogo')
@login_required
def catalogo_view():
    return render_template('catalogo.html', productos=load_data('productos.json'))

@app.route('/ventas', methods=['GET', 'POST'])
@login_required
def ventas_view():
    productos = load_data('productos.json')
    clientes = load_data('clientes.json')
    ventas = load_data('ventas.json')
    
    if request.method == 'POST':
        try:
            id_cliente = int(request.form.get('id_cliente', 0))
            id_producto = int(request.form.get('id_producto', 0))
            cantidad_vender = int(request.form.get('cantidad', 0))
            
            prod_obj = next((p for p in productos if p['id_producto'] == id_producto), None)
            if not prod_obj or prod_obj.get('stock', 0) < cantidad_vender or cantidad_vender <= 0:
                raise ValueError("Datos de venta inválidos o stock insuficiente.")
            
            prod_obj['stock'] -= cantidad_vender
            save_data('productos.json', productos)
            
            ventas.append({
                'id_venta': len(ventas) + 1, 'id_cliente': id_cliente, 'id_producto': id_producto,
                'fecha': datetime.date.today().isoformat(), 'cantidad': cantidad_vender, 'total': prod_obj['precio'] * cantidad_vender
            })
            save_data('ventas.json', ventas)
            
            cli_obj = next((c for c in clientes if c['id_cliente'] == id_cliente), None)
            registrar_actividad("Venta", f"Venta de {cantidad_vender} uds de '{prod_obj['nombre_producto']}' a {cli_obj['nombre'] if cli_obj else 'Desconocido'}. Total: ${prod_obj['precio'] * cantidad_vender}.", "ventas")
            return redirect(url_for('ventas_view'))
        except Exception as e:
            return render_template('ventas.html', productos=productos, clientes=clientes, ventas=ventas, error=str(e))
            
    return render_template('ventas.html', productos=productos, clientes=clientes, ventas=ventas, error=None)

@app.route('/registro')
@login_required
def registro_view():
    return render_template('registro.html', logs=load_data('registro_actividad.json'))

@app.route('/exportar_registro')
@login_required
def exportar_registro():
    logs = load_data('registro_actividad.json')
    def generate():
        yield "ID,Fecha,Usuario,Accion,Categoria,Detalles\n"
        for log in logs:
            detalles = log.get('detalles', '').replace(',', ' -').replace('\n', ' ')
            yield f"{log.get('id')},{log.get('fecha')},{log.get('usuario')},{log.get('accion')},{log.get('categoria')},{detalles}\n"
    return Response(generate(), mimetype="text/csv", headers={"Content-Disposition": "attachment;filename=registro_marcani.csv"})

@app.errorhandler(404)
def page_not_found(e): return redirect(url_for('login'))

@app.route('/manifest.json')
def serve_manifest(): return app.send_static_file('manifest.json')
@app.route('/sw.js')
def serve_sw(): return app.send_static_file('sw.js')

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 5000)), debug=False)