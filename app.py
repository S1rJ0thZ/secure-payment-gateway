import os
from flask import Flask, flash, redirect, render_template, request, url_for

app = Flask(__name__)
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', 'development-only-change-me')


@app.get('/')
def home():
    return render_template('index.html')


@app.post('/login')
def login():
    # Authentication will be connected to the User/Account tables later.
    flash('Authentication is not connected yet.', 'info')
    return redirect(url_for('home') + '#access')


@app.route('/register/customer', methods=['GET', 'POST'])
def register_customer():
    if request.method == 'POST':
        flash('Customer registration will be connected to the database next.', 'info')
        return redirect(url_for('register_customer'))
    return render_template('register-customer.html')


@app.route('/register/merchant', methods=['GET', 'POST'])
def register_merchant():
    if request.method == 'POST':
        flash('Merchant registration will be connected to the database next.', 'info')
        return redirect(url_for('register_merchant'))
    return render_template('register-merchant.html')


# Temporary direct routes for frontend development only.
# Protect these with login/session + role checks when authentication is implemented.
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
