import { Component, type ErrorInfo, type ReactNode } from 'react';

interface ErrorBoundaryProps {
  children: ReactNode;
}

interface ErrorBoundaryState {
  hasError: boolean;
  message: string;
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { hasError: false, message: '' };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return {
      hasError: true,
      message: error.message || 'An unexpected rendering error occurred.',
    };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('Unhandled UI error:', error, info.componentStack);
  }

  private handleReload = () => {
    this.setState({ hasError: false, message: '' });
    window.location.reload();
  };

  render(): ReactNode {
    if (this.state.hasError) {
      return (
        <main className="flex min-h-screen items-center justify-center bg-steel-bg p-6">
          <div className="w-full max-w-lg rounded-md border border-status-err/40 bg-white p-6 shadow-sm">
            <h1 className="text-lg font-semibold text-status-err">
              Application Error
            </h1>
            <p className="mt-2 text-sm text-ink-muted">{this.state.message}</p>
            <button
              type="button"
              onClick={this.handleReload}
              className="mt-4 rounded bg-accent px-4 py-2 text-sm font-semibold text-white hover:bg-accent-hover"
            >
              Reload application
            </button>
          </div>
        </main>
      );
    }
    return this.props.children;
  }
}
