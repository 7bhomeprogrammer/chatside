import os
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, session
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from flask_socketio import SocketIO, emit
from datetime import datetime

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

app = Flask(__name__)
app.config['SECRET_KEY'] = 'dev-secret-key'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(BASE_DIR, 'chat.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='eventlet')

# -------- Models --------
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(128), nullable=False)
    nickname = db.Column(db.String(64), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Message(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    sender_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    recipient_id = db.Column(db.Integer, nullable=True)
    text = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

# -------- Helpers --------
def current_user():
    user_id = session.get('user_id')
    if user_id:
        return User.query.get(user_id)
    return None

def login_required(f):
    def wrapper(*args, **kwargs):
        if not current_user():
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    wrapper.__name__ = f.__name__
    return wrapper

# -------- Routes --------
@app.route('/')
@login_required
def index():
    return render_template('index.html', user=current_user())

@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user():
        return redirect(url_for('index'))
    if request.method == 'POST':
        email = request.form['email'].strip().lower()
        password = request.form['password']
        nickname = request.form.get('nickname') or email.split('@')[0]
        if not email or not password:
            flash('Введите email и пароль')
            return redirect(url_for('register'))
        if User.query.filter_by(email=email).first():
            flash('Пользователь с таким email уже существует')
            return redirect(url_for('register'))
        user = User(email=email, password_hash=generate_password_hash(password), nickname=nickname)
        db.session.add(user)
        db.session.commit()
        session['user_id'] = user.id
        return redirect(url_for('index'))
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user():
        return redirect(url_for('index'))
    if request.method == 'POST':
        email = request.form['email'].strip().lower()
        password = request.form['password']
        user = User.query.filter_by(email=email).first()
        if user and user.check_password(password):
            session['user_id'] = user.id
            return redirect(url_for('index'))
        flash('Неверный email или пароль')
        return redirect(url_for('login'))
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.pop('user_id', None)
    return redirect(url_for('login'))

# -------- SocketIO --------
connected_users = {}
user_sid_map = {}

def private_room_id(a, b):
    a, b = int(a), int(b)
    return f"private_{min(a,b)}_{max(a,b)}"

@socketio.on('connect')
def on_connect():
    pass

@socketio.on('join')
def on_join(data=None):
    user = current_user()
    if not user:
        return
    sid = request.sid
    connected_users[sid] = user.id
    user_sid_map[user.id] = sid
    users = [{'id': u.id, 'nickname': u.nickname} for u in User.query.all()]
    emit('user_list', users, broadcast=True)
    emit('system_message', {'text': f"{user.nickname} присоединился к чату", 'time': datetime.utcnow().isoformat()}, broadcast=True)

@socketio.on('disconnect')
def on_disconnect():
    sid = request.sid
    uid = connected_users.get(sid)
    if uid:
        connected_users.pop(sid, None)
        user_sid_map.pop(uid, None)
        users = [{'id': u.id, 'nickname': u.nickname} for u in User.query.all()]
        emit('user_list', users, broadcast=True)
        u = User.query.get(uid)
        if u:
            emit('system_message', {'text': f"{u.nickname} вышел из чата", 'time': datetime.utcnow().isoformat()}, broadcast=True)

@socketio.on('public_message')
def handle_public_message(data):
    user = current_user()
    if not user: return
    text = data.get('text','').strip()
    if not text: return
    msg = Message(sender_id=user.id, recipient_id=None, text=text)
    db.session.add(msg)
    db.session.commit()
    payload = {'id': msg.id, 'sender_id': user.id, 'sender_nickname': user.nickname, 'recipient_id': None, 'text': text, 'created_at': msg.created_at.isoformat()}
    emit('public_message', payload, broadcast=True)

# -------- DB Init --------
def init_db():
    with app.app_context():
        db.create_all()

if __name__ == '__main__':
    init_db()
    socketio.run(app, host='0.0.0.0', port=5000, debug=True)
