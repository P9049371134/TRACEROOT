import { useState, type FormEvent } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { ApiClientError } from '../api/client';
import { useAuth } from '../context/AuthContext';

export function LoginPage() {
  const { login, sessionExpired, clearSessionExpired } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams] = useSearchParams();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const isExpired = sessionExpired || searchParams.get('expired') === '1';
  const fromPath =
    (location.state as { from?: string } | null)?.from ?? '/';

  const handleSubmit = async (ev: FormEvent) => {
    ev.preventDefault();
    setError(null);
    clearSessionExpired();

    const trimmedEmail = email.trim();
    if (!trimmedEmail || !trimmedEmail.includes('@')) {
      setError('Enter a valid email address.');
      return;
    }
    if (!password) {
      setError('Enter your password.');
      return;
    }

    setSubmitting(true);
    try {
      const me = await login(trimmedEmail, password);
      if (!me.active_organization) {
        navigate('/select-organization', { replace: true });
      } else {
        navigate(fromPath === '/login' ? '/' : fromPath, { replace: true });
      }
    } catch (err) {
      if (err instanceof ApiClientError) {
        setError(err.message);
      } else {
        setError('Unable to sign in. Please try again.');
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-navy p-4">
      <div className="w-full max-w-md overflow-hidden rounded-lg border border-navy-border bg-white shadow-xl">
        <div className="border-b border-steel-line bg-[#f8fafc] px-6 py-5">
          <div className="flex items-center gap-2.5">
            <span className="h-3 w-3 rounded-sm bg-[#10b981]" aria-hidden="true" />
            <span className="text-xl font-bold tracking-[0.12em] text-navy">TRACEROOT</span>
            <span className="rounded bg-steel px-1.5 py-0.5 font-mono text-[11px] font-semibold text-navy">
              2.0
            </span>
          </div>
          <p className="mt-1.5 text-xs text-ink-muted">
            Industrial Material Traceability &amp; Manufacturing Platform
          </p>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} noValidate className="space-y-4 px-6 py-6">
          <h1 className="text-lg font-semibold text-navy">Sign in to your factory</h1>

          {isExpired && !error && (
            <div
              role="status"
              className="rounded border border-status-warn/40 bg-[#fff7e6] px-3 py-2 text-xs text-[#8a5a0b]"
            >
              Your session has expired. Please sign in again.
            </div>
          )}

          {error && (
            <div
              role="alert"
              className="rounded border border-status-err/40 bg-[#fde8e8] px-3 py-2 text-xs text-[#8f1d1d]"
            >
              {error}
            </div>
          )}

          <div>
            <label htmlFor="login-email" className="block text-xs font-semibold text-[#3a4558]">
              Work email
            </label>
            <input
              id="login-email"
              name="email"
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="operator@factory.in"
              className="mt-1 w-full rounded border border-steel-strong px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
            />
          </div>

          <div>
            <label htmlFor="login-password" className="block text-xs font-semibold text-[#3a4558]">
              Password
            </label>
            <div className="relative mt-1">
              <input
                id="login-password"
                name="password"
                type={showPassword ? 'text' : 'password'}
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="w-full rounded border border-steel-strong px-3 py-2 pr-16 text-sm text-ink focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
              />
              <button
                type="button"
                onClick={() => setShowPassword((prev) => !prev)}
                aria-label={showPassword ? 'Hide password' : 'Show password'}
                className="absolute inset-y-0 right-0 px-3 text-xs font-semibold text-ink-muted hover:text-navy"
              >
                {showPassword ? 'Hide' : 'Show'}
              </button>
            </div>
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded bg-navy px-4 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-navy-hover disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting ? 'Signing in…' : 'Sign in'}
          </button>

          <div className="space-y-2 border-t border-steel-line pt-4 text-xs text-ink-muted">
            <div className="flex items-center justify-between">
              <Link to="/accept-invitation" className="font-medium text-accent hover:underline">
                Join factory with invitation token
              </Link>
              <Link to="/system-status" className="hover:underline">
                System status
              </Link>
            </div>
            <p className="text-[11px] leading-relaxed text-[#6b7280]">
              New factory administrators must be initialized locally using the secure setup CLI.
              Forgot your password? Contact your Factory Administrator or use the secure recovery CLI.
            </p>
          </div>
        </form>
        <Link to="/demo" className="block border-t border-steel-line bg-emerald-50 p-4 text-center font-semibold text-emerald-900 hover:underline">
          Explore the sample factory →
        </Link>
      </div>
      <p className="mt-4 text-center text-xs text-[#8e9bb3]">
        Authorized factory personnel only. Access is logged and audited.
      </p>
    </main>
  );
}
