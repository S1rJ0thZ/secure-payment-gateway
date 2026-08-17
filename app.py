import os
from datetime import timedelta

from flask import Flask, flash, redirect, render_template, request, url_for
from database import init_database
from login import login_blueprint, role_required

app = Flask(__name__)
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', 'development-only-change-me')
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=30)
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
init_database(app)
app.register_blueprint(login_blueprint)

@app.get('/')
def home():
    return render_template('index.html')

@app.route('/register/customer', methods=['GET', 'POST'])
def register_customer():
    if request.method == 'POST':
        flash('Customer registration backend is not connected yet.', 'info')
        return redirect(url_for('register_customer'))
    return render_template('register-customer.html')

@app.route('/register/merchant', methods=['GET', 'POST'])
def register_merchant():
    if request.method == 'POST':
        flash('Merchant registration backend is not connected yet.', 'info')
        return redirect(url_for('register_merchant'))
    return render_template('register-merchant.html')

@app.get('/customer')
@role_required('customer')
def customer_portal():
    return render_template('customer.html')

@app.get('/merchant')
@role_required('merchant')
def merchant_portal():
    return render_template('merchant.html')

@app.get('/admin')
@role_required('admin')
def admin_portal():
    return render_template('admin.html')

if __name__ == '__main__':
    app.run(debug=True)
