import { useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { acceptInvitationRequest } from '../api/auth';
import { ApiClientError } from '../api/client';

export function AcceptInvitationPage() {
  const [token, setToken] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<{
    email: string;
    organization_name: string;
    organization_code: string;
  } | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (ev: FormEvent) => {
    ev.preventDefault();
    setError(null);
    if (!token.trim() || !password) {
      setError('Enter both your activation token and password.');
      return;
    }
    setSubmitting(true);
    try {
      const res = await acceptInvitationRequest(token.trim(), password);
      setSuccess({
        email: res.email,
        organization_name: res.organization_name,
        organization_code: res.organization_code,
      });
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : 'Unable to accept invitation.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-navy p-4">
      <div className="w-full max-w-md rounded-lg border border-navy-border bg-white p-6 shadow-xl">
        <h1 className="text-lg font-semibold text-navy">Activate Factory Membership</h1>
        <p className="mt-1 text-xs text-ink-muted">
          Enter the one-time activation token provided by your Factory Administrator. Existing
          TRACEROOT accounts must enter their current password to approve the new membership.
        </p>

        {success ? (
          <div className="mt-4 space-y-4">
            <div className="rounded border border-status-ok/40 bg-[#def5e7] px-3 py-3 text-sm text-[#14693a]">
              Membership activated for <strong>{success.email}</strong> in{' '}
              <strong>
                {success.organization_name} ({success.organization_code})
              </strong>
              .
            </div>
            <Link
              to="/login"
              className="block w-full rounded bg-navy px-4 py-2.5 text-center text-sm font-semibold text-white hover:bg-navy-hover"
            >
              Proceed to sign in
            </Link>
          </div>
        ) : (
          <form onSubmit={(e) => void handleSubmit(e)} noValidate className="mt-4 space-y-4">
            {error && (
              <div
                role="alert"
                className="rounded border border-status-err/40 bg-[#fde8e8] px-3 py-2 text-xs text-[#8f1d1d]"
              >
                {error}
              </div>
            )}

            <div>
              <label htmlFor="inv-token" className="block text-xs font-semibold text-[#3a4558]">
                One-time activation token
              </label>
              <input
                id="inv-token"
                type="text"
                required
                value={token}
                onChange={(e) => setToken(e.target.value)}
                className="mt-1 w-full rounded border border-steel-strong px-3 py-2 font-mono text-xs text-ink"
              />
            </div>

            <div>
              <label htmlFor="inv-password" className="block text-xs font-semibold text-[#3a4558]">
                Password (new account) or current password (existing account)
              </label>
              <div className="relative mt-1">
                <input
                  id="inv-password"
                  type={showPassword ? 'text' : 'password'}
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full rounded border border-steel-strong px-3 py-2 pr-16 text-sm text-ink"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  className="absolute inset-y-0 right-0 px-3 text-xs font-semibold text-ink-muted hover:text-navy"
                >
                  {showPassword ? 'Hide' : 'Show'}
                </button>
              </div>
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded bg-navy px-4 py-2.5 text-sm font-semibold text-white hover:bg-navy-hover disabled:opacity-60"
            >
              {submitting ? 'Activating…' : 'Activate membership'}
            </button>

            <div className="border-t border-steel-line pt-3 text-xs text-ink-muted">
              <Link to="/login" className="text-accent hover:underline">
                ← Back to sign in
              </Link>
            </div>
          </form>
        )}
      </div>
    </main>
  );
}
