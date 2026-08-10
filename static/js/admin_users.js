// User Management page: populate the shared modals from data-* attributes on
// the row action buttons (keeps Jinja out of executable script, per project
// convention).
document.addEventListener('DOMContentLoaded', () => {
  const show = (id) => new bootstrap.Modal(document.getElementById(id)).show();
  const action = (uid, suffix) => `/admin/users/${uid}/${suffix}`;

  document.querySelectorAll('.user-edit-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.getElementById('editUserForm').action = action(btn.dataset.userId, 'edit');
      document.getElementById('editUserName').textContent = btn.dataset.username;
      document.getElementById('editFullname').value = btn.dataset.fullname;
      const role = document.getElementById('editRole');
      role.value = btn.dataset.role;
      const isSelf = btn.dataset.isSelf === '1';
      role.disabled = isSelf;
      document.getElementById('editRoleSelfNote').classList.toggle('d-none', !isSelf);
      show('editUserModal');
    });
  });

  document.querySelectorAll('.user-reset-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const form = document.getElementById('resetPwForm');
      form.action = action(btn.dataset.userId, 'reset-password');
      form.reset();
      document.getElementById('resetPwName').textContent = btn.dataset.username;
      show('resetPwModal');
    });
  });

  document.querySelectorAll('.user-toggle-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (btn.disabled) return;
      document.getElementById('toggleUserForm').action = action(btn.dataset.userId, 'toggle-status');
      const deactivating = btn.dataset.status === 'active';
      document.getElementById('toggleUserMsg').textContent = deactivating
        ? `Deactivate "${btn.dataset.username}"? They will no longer be able to sign in, and any open session ends immediately.`
        : `Reactivate "${btn.dataset.username}"? They will be able to sign in again.`;
      const submit = document.getElementById('toggleUserSubmit');
      submit.textContent = deactivating ? 'Deactivate' : 'Reactivate';
      submit.className = deactivating
        ? 'btn btn-warning btn-sm px-4 fw-semibold'
        : 'btn btn-success btn-sm px-4 fw-semibold';
      show('toggleUserModal');
    });
  });

  document.querySelectorAll('.user-delete-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (btn.disabled) return;
      document.getElementById('deleteUserForm').action = action(btn.dataset.userId, 'delete');
      document.getElementById('deleteUserName').textContent = btn.dataset.username;
      show('deleteUserModal');
    });
  });
});
