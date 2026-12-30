import { Link } from 'react-router-dom';

export function NotFoundPage() {
  return (
    <div className="rounded-md border border-steel-line bg-white p-6">
      <h1 className="text-xl font-bold text-navy">Page not found</h1>
      <p className="mt-2 text-sm text-ink-muted">
        The requested route does not exist or may have moved.
      </p>
      <Link
        to="/"
        className="mt-4 inline-block rounded bg-accent px-4 py-2 text-sm font-semibold text-white hover:bg-accent-hover"
      >
        Return to Workspace
      </Link>
    </div>
  );
}
