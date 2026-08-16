import os
from flask import Flask, flash, redirect, render_template, request, url_for
from database import init_database

app = Flask(__name__)
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', 'development-only-change-me')
init_database(app)

@app.get('/')
def home():
    return render_template('index.html')

@app.post('/login')
def login():
    # TODO: replace with User lookup + password verification + Flask session.
    flash('Authentication backend is not connected yet.', 'info')
    return redirect(url_for('home') + '#access')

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

# Temporary frontend-development routes. Protect these with role-based sessions later.
@app.get('/customer')
def customer_portal():
    return render_template('customer.html')

@app.get('/merchant')
def merchant_portal():
    return render_template('merchant.html')

@app.get('/admin')
def admin_portal():
    return render_template('admin.html')

if __name__ == '__main__':
    app.run(debug=True)
