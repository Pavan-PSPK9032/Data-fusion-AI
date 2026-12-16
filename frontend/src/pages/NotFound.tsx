import { Link } from "react-router-dom";
import { Home } from "lucide-react";

export default function NotFound() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-3 bg-ink-50 px-4 text-center">
      <div className="text-5xl font-extrabold text-ink-300">404</div>
      <h1 className="text-lg font-semibold text-ink-900">This page does not exist</h1>
      <p className="text-sm text-ink-500">Check the address, or go back to your dashboard.</p>
      <Link to="/app" className="btn-primary mt-2">
        <Home className="h-4 w-4" /> Back to dashboard
      </Link>
    </div>
  );
}
