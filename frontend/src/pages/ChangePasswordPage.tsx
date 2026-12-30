import { useState, type FormEvent } from 'react';
import { changePasswordRequest } from '../api/auth';
import { ApiClientError } from '../api/client';

export function ChangePasswordPage() {
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (ev: FormEvent) => {
    ev.preventDefault();
    setError(null);
    setMessage(null);
    if (!currentPassword || !newPassword) {
      setError('Fill in all password fields.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('New password and confirmation do not match.');
      return;
    }
    setSubmitting(true);
    try {
      const res = await changePasswordRequest(currentPassword, newPassword);
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      setMessage(
        `Password updated successfully. ${res.revoked_other_sessions} other active session(s) revoked.`,
      );
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : 'Could not change password.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="max-w-lg space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-navy">Change Password</h1>
        <p className="mt-0.5 text-sm text-ink-muted">
          Updating your password rotates your current session and revokes all other devices.
        </p>
      </div>

      <form
        onSubmit={(e) => void handleSubmit(e)}
        noValidate
        className="space-y-4 rounded-md border border-steel-line bg-white p-5"
      >
        {error && (
          <div role="alert" className="rounded border border-status-err/40 bg-[#fde8e8] px-3 py-2 text-xs text-[#8f1d1d]">
            {error}
          </div>
        )}
        {message && (
          <div role="status" className="rounded border border-status-ok/40 bg-[#def5e7] px-3 py-2 text-xs text-[#14693a]">
            {message}
          </div>
        )}

        <div>
          <label htmlFor="cp-current" className="block text-xs font-semibold text-[#3a4558]">
            Current password
          </label>
          <input
            id="cp-current"
            type="password"
            autoComplete="current-password"
            value={currentPassword}
            onChange={(e) => setCurrentPassword(e.target.value)}
            className="mt-1 w-full rounded border border-steel-strong px-3 py-2 text-sm"
          />
        </div>

        <div>
          <label htmlFor="cp-new" className="block text-xs font-semibold text-[#3a4558]">
            New password (minimum 10 characters)
          </label>
          <input
            id="cp-new"
            type="password"
            autoComplete="new-password"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
            className="mt-1 w-full rounded border border-steel-strong px-3 py-2 text-sm"
          />
        </div>

        <div>
          <label htmlFor="cp-confirm" className="block text-xs font-semibold text-[#3a4558]">
            Confirm new password
          </label>
          <input
            id="cp-confirm"
            type="password"
            autoComplete="new-password"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            className="mt-1 w-full rounded border border-steel-strong px-3 py-2 text-sm"
          />
        </div>

        <button
          type="submit"
          disabled={submitting}
          className="rounded bg-navy px-4 py-2 text-sm font-semibold text-white hover:bg-navy-hover disabled:opacity-60"
        >
          {submitting ? 'Updating…' : 'Update password'}
        </button>
      </form>
    </div>
  );
}
