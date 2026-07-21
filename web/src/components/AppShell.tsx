import { Outlet } from "react-router-dom";
import { Sidebar } from "./Sidebar";

// Two-column app frame: fixed ink sidebar + scrolling content. Pages render
// their own <TopBar/> as the first child of the content area.
export function AppShell() {
  return (
    <div className="flex min-h-screen bg-bg">
      <Sidebar />
      <main className="flex-1 min-w-0 flex flex-col">
        <Outlet />
      </main>
    </div>
  );
}
