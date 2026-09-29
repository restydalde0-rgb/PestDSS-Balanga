// Backup & Restore page: a confirmation dialog before the restore form is
// submitted. One click on "Yes, restore now" confirms; it sets the hidden
// "confirmed" field that admin.backups_restore requires.
document.addEventListener('DOMContentLoaded', () => {
  const btn       = document.getElementById('restoreConfirmBtn');
  const form      = document.getElementById('restoreForm');
  const file      = document.getElementById('restoreFile');
  const modal     = document.getElementById('restoreConfirmModal');
  const confirmed = document.getElementById('restoreConfirmed');
  if (!btn || !form || !confirmed) return;

  // Require a file before the confirm dialog is useful.
  modal.addEventListener('show.bs.modal', (ev) => {
    if (!file.files || file.files.length === 0) {
      ev.preventDefault();
      file.reportValidity();
    }
    btn.disabled = false;
  });

  btn.addEventListener('click', () => {
    btn.disabled = true;
    confirmed.value = 'yes';
    form.submit();
  });
});
