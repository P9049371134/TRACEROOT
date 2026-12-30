interface PaginationBarProps {
  page: number;
  pageSize: number;
  total: number;
  onPageChange: (nextPage: number) => void;
  disabled?: boolean;
}

export function PaginationBar({
  page,
  pageSize,
  total,
  onPageChange,
  disabled = false,
}: PaginationBarProps) {
  const totalPages = Math.max(1, Math.ceil(total / Math.max(1, pageSize)));
  if (total <= 0) return null;
  const start = (page - 1) * pageSize + 1;
  const end = Math.min(total, page * pageSize);

  return (
    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-steel-line px-4 py-2.5 text-xs text-ink-muted">
      <span>
        Showing {start}–{end} of {total}
      </span>
      <div className="flex items-center gap-2">
        <button
          type="button"
          disabled={disabled || page <= 1}
          onClick={() => onPageChange(Math.max(1, page - 1))}
          className="rounded border border-steel-strong bg-white px-2.5 py-1 font-medium text-ink hover:bg-steel-bg disabled:opacity-40"
        >
          Previous
        </button>
        <span className="font-mono text-ink">
          Page {page} / {totalPages}
        </span>
        <button
          type="button"
          disabled={disabled || page >= totalPages}
          onClick={() => onPageChange(Math.min(totalPages, page + 1))}
          className="rounded border border-steel-strong bg-white px-2.5 py-1 font-medium text-ink hover:bg-steel-bg disabled:opacity-40"
        >
          Next
        </button>
      </div>
    </div>
  );
}
