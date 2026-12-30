import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  Activity,
  BarChart3,
  Brain,
  Database,
  ExternalLink,
  GitBranch,
  HeartPulse,
  LayoutGrid,
  Menu,
  Scale,
  Search,
  ShieldAlert,
  X,
} from "lucide-react";
import { NAV_GROUPS, ROUTES, getRouteDef, type RouteId } from "../utils/routes";
import { DataStackLogoMark } from "./BlueprintPatterns";

const ROUTE_ICONS: Record<RouteId, typeof LayoutGrid> = {
  overview: LayoutGrid,
  transactions: Database,
  investigation: ShieldAlert,
  "model-performance": BarChart3,
  explainability: Brain,
  "model-registry": GitBranch,
  drift: Activity,
  "risk-policy": Scale,
  "system-health": HeartPulse,
};

export function AppShell({
  activeRoute,
  onNavigate,
  children,
}: {
  activeRoute: RouteId;
  onNavigate: (route: RouteId) => void;
  children: ReactNode;
}) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchFocused, setSearchFocused] = useState(false);
  const searchContainerRef = useRef<HTMLDivElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);

  const currentRoute = getRouteDef(activeRoute);

  const searchResults = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return [];
    return ROUTES.filter(
      (r) =>
        r.label.toLowerCase().includes(q) ||
        r.group.toLowerCase().includes(q) ||
        r.description.toLowerCase().includes(q) ||
        r.keywords.some((kw) => kw.includes(q)),
    );
  }, [searchQuery]);

  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        setMobileOpen(false);
        setSearchFocused(false);
        searchInputRef.current?.blur();
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        searchInputRef.current?.focus();
      }
    }
    function handlePointerDown(e: MouseEvent) {
      if (searchContainerRef.current && !searchContainerRef.current.contains(e.target as Node)) {
        setSearchFocused(false);
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    document.addEventListener("mousedown", handlePointerDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      document.removeEventListener("mousedown", handlePointerDown);
    };
  }, []);

  function selectRoute(id: RouteId) {
    onNavigate(id);
    setMobileOpen(false);
    setSearchQuery("");
    setSearchFocused(false);
  }

  function renderNavContent() {
    return (
      <div className="flex h-full flex-col">
        <div className="border-b border-[#E5E7EB] p-6">
          <button
            type="button"
            onClick={() => selectRoute("overview")}
            className="flex w-full items-center gap-3 text-left"
          >
            <DataStackLogoMark className="h-8 w-8 shrink-0" />
            <div>
              <p className="text-[9px] font-bold uppercase tracking-[0.14em] text-[#6B7280]">
                FINANCIAL INTELLIGENCE
              </p>
              <p className="text-[15px] font-bold tracking-tight text-[#111827]">DataStack</p>
            </div>
          </button>
        </div>

        <nav aria-label="Primary Navigation" className="flex-1 space-y-6 overflow-y-auto px-3 py-5">
          {NAV_GROUPS.map((group) => (
            <div key={group} className="space-y-1">
              <p className="px-3 pb-1 text-[10px] font-bold uppercase tracking-[0.12em] text-[#6B7280]">
                {group}
              </p>
              {ROUTES.filter((r) => r.group === group).map((route) => {
                const Icon = ROUTE_ICONS[route.id];
                const active = route.id === activeRoute;
                return (
                  <button
                    key={route.id}
                    type="button"
                    aria-current={active ? "page" : undefined}
                    onClick={() => selectRoute(route.id)}
                    className={`flex w-full items-center gap-2.5 rounded-[8px] px-3 py-2 text-left text-[12px] transition-all duration-150 ${
                      active
                        ? "border border-[#E5E7EB] bg-white font-bold text-[#111827] shadow-sm"
                        : "border border-transparent font-medium text-[#6B7280] hover:border-[#E5E7EB] hover:bg-[#FAFAFA] hover:text-[#111827]"
                    }`}
                  >
                    <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span className="truncate">{route.label}</span>
                  </button>
                );
              })}
            </div>
          ))}
        </nav>

        <div className="border-t border-[#E5E7EB] p-4">
          <a
            href="https://github.com/thekartikingle/DataStack"
            target="_blank"
            rel="noreferrer"
            className="flex items-center justify-between rounded-[8px] border border-[#E5E7EB] bg-white px-3 py-2 text-[11px] font-bold text-[#111827] transition-colors duration-150 hover:border-[#111827]"
          >
            <span>GitHub Repository</span>
            <ExternalLink className="h-3.5 w-3.5 shrink-0 text-[#6B7280]" aria-hidden="true" />
          </a>
          <div className="mt-3 space-y-1 px-1">
            <p className="text-[10px] font-bold uppercase tracking-[0.14em] text-[#111827]">
              DATASTACK
            </p>
            <p className="whitespace-nowrap text-[9.5px] tracking-tight text-[#6B7280]">
              Designed &amp; Developed by{" "}
              <strong className="font-bold text-[#111827]">Kartik Ingle</strong>
            </p>
            <p className="whitespace-nowrap text-[9.5px] tracking-tight text-[#6B7280]">
              &copy; 2026 Kartik Ingle. All rights reserved.
            </p>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen w-full overflow-x-hidden bg-[#F3F4F6] text-[#111827]">
      {/* Fixed desktop sidebar */}
      <aside className="hidden lg:fixed lg:inset-y-0 lg:left-0 lg:z-30 lg:block lg:w-64 lg:border-r lg:border-[#E5E7EB] lg:bg-[#F3F4F6]">
        {renderNavContent()}
      </aside>

      {/* Mobile navigation drawer */}
      {mobileOpen ? (
        <div className="fixed inset-0 z-50 flex lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation menu">
          <button
            type="button"
            aria-label="Close navigation menu"
            className="fixed inset-0 bg-[#111827]/25"
            onClick={() => setMobileOpen(false)}
          />
          <div className="relative z-10 flex h-full w-64 max-w-[82vw] flex-col border-r border-[#E5E7EB] bg-[#F3F4F6]">
            <button
              type="button"
              aria-label="Close menu"
              onClick={() => setMobileOpen(false)}
              className="absolute right-3 top-3 rounded-md border border-[#E5E7EB] bg-white p-1.5 text-[#111827] hover:border-[#111827]"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
            {renderNavContent()}
          </div>
        </div>
      ) : null}

      {/* Main content area */}
      <div className="flex min-w-0 flex-1 flex-col lg:pl-64">
        <header className="sticky top-0 z-20 flex h-16 items-center justify-between gap-3 border-b border-[#E5E7EB] bg-[#F3F4F6]/95 px-4 backdrop-blur-sm sm:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              aria-label="Open navigation menu"
              aria-expanded={mobileOpen}
              onClick={() => setMobileOpen(true)}
              className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-md border border-[#E5E7EB] bg-white text-[#111827] transition-colors duration-150 hover:border-[#111827] lg:hidden"
            >
              <Menu className="h-4 w-4" aria-hidden="true" />
            </button>

            <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-2 text-[11px]">
              <span className="hidden text-[10px] font-bold uppercase tracking-[0.12em] text-[#6B7280] sm:inline">
                {currentRoute.group}
              </span>
              <span className="hidden text-[#6B7280] sm:inline" aria-hidden="true">
                /
              </span>
              <span className="truncate font-bold text-[#111827]">{currentRoute.label}</span>
            </nav>
          </div>

          <div className="flex shrink-0 items-center gap-3">
            <div ref={searchContainerRef} className="relative hidden sm:block">
              <label htmlFor="module-search" className="sr-only">
                Search dashboard modules
              </label>
              <Search
                className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#6B7280]"
                aria-hidden="true"
              />
              <input
                ref={searchInputRef}
                id="module-search"
                type="search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onFocus={() => setSearchFocused(true)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && searchResults[0]) {
                    selectRoute(searchResults[0].id);
                  }
                }}
                placeholder="Search modules..."
                className={`h-9 rounded-[8px] border border-[#E5E7EB] bg-white pl-8 pr-3 text-[11px] text-[#111827] placeholder:text-[#6B7280] transition-all duration-150 hover:border-[#111827] focus:border-[#111827] focus:outline-none ${
                  searchFocused ? "w-64" : "w-48"
                }`}
              />
              {searchFocused && searchQuery.trim() ? (
                <div
                  role="listbox"
                  aria-label="Matching modules"
                  className="absolute right-0 top-11 z-40 w-72 overflow-hidden rounded-[8px] border border-[#E5E7EB] bg-white shadow-sm"
                >
                  {searchResults.length > 0 ? (
                    searchResults.map((item) => (
                      <button
                        key={item.id}
                        type="button"
                        role="option"
                        aria-selected={item.id === activeRoute}
                        onClick={() => selectRoute(item.id)}
                        className="block w-full border-b border-[#E5E7EB] px-3 py-2 text-left last:border-b-0 hover:bg-[#FAFAFA]"
                      >
                        <p className="text-[11px] font-bold text-[#111827]">{item.label}</p>
                        <p className="text-[9px] font-bold uppercase tracking-wider text-[#6B7280]">
                          {item.group}
                        </p>
                      </button>
                    ))
                  ) : (
                    <p className="px-3 py-2.5 text-[11px] text-[#6B7280]">No matching modules.</p>
                  )}
                </div>
              ) : null}
            </div>

            <div
              title="DataStack Local Workspace"
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-[8px] border border-[#111827] bg-white text-[11px] font-bold tracking-wider text-[#111827]"
            >
              DS
            </div>
          </div>
        </header>

        <main className="mx-auto w-full max-w-7xl min-w-0 flex-1 space-y-6 p-4 sm:p-6">
          {children}
        </main>
      </div>
    </div>
  );
}
