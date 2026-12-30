import { X } from 'lucide-react';
import { useEffect, useId, useState, type FormEvent } from 'react';

interface ReasonPromptModalProps {
  title: string;
  description?: string;
  label?: string;
  placeholder?: string;
  confirmLabel?: string;
  confirmVariant?: 'primary' | 'danger';
  minLength?: number;
  maxLength?: number;
  initialValue?: string;
  submitting?: boolean;
  error?: string | null;
  onConfirm: (value: string) => void;
  onClose: () => void;
}

/** Accessible replacement for window.prompt() styled after InlineCreateModal. */
export function ReasonPromptModal({
  title,
  description,
  label = 'Reason *',
  placeholder = 'Enter reason…',
  confirmLabel = 'Confirm',
  confirmVariant = 'primary',
  minLength = 3,
  maxLength = 1000,
  initialValue = '',
  submitting = false,
  error = null,
  onConfirm,
  onClose,
}: ReasonPromptModalProps) {
  const titleId = useId();
  const [value, setValue] = useState(initialValue);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !submitting) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose, submitting]);

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    e.stopPropagation();
    const trimmed = value.trim();
    if (trimmed.length < minLength) {
      setLocalError(
        minLength > 1
          ? `Please enter at least ${minLength} characters.`
          : 'This field is required.',
      );
      return;
    }
    setLocalError(null);
    onConfirm(trimmed);
  };

  const shownErr = error || localError;
  const btnCls =
    confirmVariant === 'danger'
      ? 'bg-status-err hover:bg-[#8f1d1d]'
      : 'bg-navy hover:bg-navy-hover';

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4"
    >
      <div className="w-full max-w-md rounded-md border border-steel-line bg-white shadow-xl">
        <div className="flex items-center justify-between border-b border-steel-line px-4 py-3">
          <h2 id={titleId} className="text-sm font-bold text-navy">
            {title}
          </h2>
          <button
            type="button"
            aria-label="Close dialog"
            disabled={submitting}
            onClick={onClose}
            className="rounded p-1 text-ink-muted hover:bg-steel-bg disabled:opacity-50"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-3 p-4 text-xs">
          {description && <p className="text-ink-muted">{description}</p>}
          {shownErr && (
            <div
              role="alert"
              className="rounded border border-status-err/40 bg-[#fde8e8] px-3 py-2 text-[#8f1d1d]"
            >
              {shownErr}
            </div>
          )}
          <label className="block">
            <span className="font-medium text-ink">{label}</span>
            <textarea
              autoFocus
              rows={3}
              maxLength={maxLength}
              placeholder={placeholder}
              value={value}
              onChange={(e) => {
                setValue(e.target.value);
                if (localError) setLocalError(null);
              }}
              className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm"
            />
          </label>
          <div className="flex items-center justify-between text-[11px] text-ink-muted">
            <span>Minimum {minLength} characters</span>
            <span>
              {value.trim().length}/{maxLength}
            </span>
          </div>
          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              disabled={submitting}
              onClick={onClose}
              className="rounded border border-steel-strong bg-white px-3.5 py-1.5 text-xs font-semibold text-ink hover:bg-steel-bg disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting || value.trim().length < minLength}
              className={`rounded px-4 py-1.5 text-xs font-semibold text-white disabled:opacity-50 ${btnCls}`}
            >
              {submitting ? 'Submitting…' : confirmLabel}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
