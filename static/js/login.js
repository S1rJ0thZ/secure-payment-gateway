document.documentElement.classList.remove('no-js');

if (window.lucide) lucide.createIcons();

const passwordInput = document.getElementById('login-password');
const passwordToggle = document.querySelector('.password-toggle');

passwordToggle?.addEventListener('click', () => {
  const passwordIsHidden = passwordInput.type === 'password';
  passwordInput.type = passwordIsHidden ? 'text' : 'password';
  passwordToggle.setAttribute('aria-label', passwordIsHidden ? 'Hide password' : 'Show password');
  passwordToggle.innerHTML = `<i data-lucide="${passwordIsHidden ? 'eye-off' : 'eye'}"></i>`;
  if (window.lucide) lucide.createIcons();
});
