import { Component, type ErrorInfo, type ReactNode } from "react";
import { AlertTriangle } from "lucide-react";

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false };

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  componentDidCatch(_error: Error, _info: ErrorInfo): void {
    // Deliberately avoid logging payload or environment data to browser console.
  }

  render(): ReactNode {
    if (this.state.hasError) {
      return (
        <div role="alert" className="bp-card mx-auto my-8 max-w-xl p-6">
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-[#111827]" aria-hidden="true" />
            <div className="space-y-2">
              <p className="bp-meta-label">Rendering Error</p>
              <h2 className="text-[16px] font-bold text-[#111827]">
                This workspace module encountered an unexpected UI error.
              </h2>
              <p className="text-[12px] text-[#6B7280]">
                No data was modified. Reload the page or switch to another module.
              </p>
              <button
                type="button"
                onClick={() => this.setState({ hasError: false })}
                className="mt-2 inline-flex items-center rounded-md border border-[#111827] bg-[#111827] px-3 py-1.5 text-[11px] font-bold uppercase tracking-wider text-white transition-colors duration-150 hover:bg-white hover:text-[#111827]"
              >
                Retry Module
              </button>
            </div>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
