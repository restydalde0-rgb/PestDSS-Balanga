// Login page: show/hide password toggle.
document.addEventListener('DOMContentLoaded', () => {
  const btn = document.getElementById('togglePasswordBtn');
  const pw  = document.getElementById('password');
  if (!btn || !pw) return;
  btn.addEventListener('click', () => {
    const show = pw.type === 'password';
    pw.type = show ? 'text' : 'password';
    btn.querySelector('i').className = show ? 'bi bi-eye-slash' : 'bi bi-eye';
    btn.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
  });
});
