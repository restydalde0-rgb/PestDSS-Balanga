// Backup & Restore page: typed-confirmation gate before submitting the
// restore form.
document.addEventListener('DOMContentLoaded', () => {
  const input = document.getElementById('restoreConfirmInput');
  const btn   = document.getElementById('restoreConfirmBtn');
  const form  = document.getElementById('restoreForm');
  const file  = document.getElementById('restoreFile');
  const modal = document.getElementById('restoreConfirmModal');
  if (!input || !btn || !form) return;

  // Require a file before the confirm modal is useful.
  modal.addEventListener('show.bs.modal', (ev) => {
    if (!file.files || file.files.length === 0) {
      ev.preventDefault();
      file.reportValidity();
    }
    input.value = '';
    btn.disabled = true;
  });

  input.addEventListener('input', () => {
    btn.disabled = input.value.trim().toUpperCase() !== 'RESTORE';
  });

  btn.addEventListener('click', () => {
    btn.disabled = true;
    form.submit();
  });
});
