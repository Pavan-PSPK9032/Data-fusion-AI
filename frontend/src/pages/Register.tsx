import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Sparkles, Eye, EyeOff } from "lucide-react";
import { toast } from "sonner";
import { useAuth } from "../context/AuthContext";
import { Spinner } from "../components/ui";

export default function Register() {
  const { register } = useAuth();
  const navigate = useNavigate();
  const [form, setForm] = useState({ full_name: "", organization: "", email: "", password: "", confirm: "" });
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const set = (k: string, v: string) => setForm((f) => ({ ...f, [k]: v }));

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (form.password.length < 8) {
      setError("The password must be at least 8 characters.");
      return;
    }
    if (form.password !== form.confirm) {
      setError("The passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      const user = await register({ email: form.email.trim(), password: form.password, full_name: form.full_name.trim(), organization: form.organization.trim() });
      toast.success(`Account created. Welcome, ${user.full_name || user.email}`);
      navigate("/app", { replace: true });
    } catch (err: any) {
      setError(err.message || "Registration failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-ink-50 px-4 py-10">
      <div className="w-full max-w-md">
        <Link to="/" className="mb-6 flex items-center justify-center gap-2.5">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-brand-500 to-brand-700 text-white">
            <Sparkles className="h-5 w-5" />
          </div>
          <span className="text-xl font-bold tracking-tight text-ink-900">DataFusion AI</span>
        </Link>
        <div className="card p-6 sm:p-7">
          <h1 className="text-lg font-semibold text-ink-900">Create your account</h1>
          <p className="mt-1 text-sm text-ink-500">Start uploading and analysing data in a minute.</p>
          {error && <div className="mt-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{error}</div>}
          <form onSubmit={submit} className="mt-5 space-y-4">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <label className="block">
                <span className="label">Full name</span>
                <input className="input" required minLength={1} maxLength={160} value={form.full_name} onChange={(e) => set("full_name", e.target.value)} placeholder="Ada Lovelace" />
              </label>
              <label className="block">
                <span className="label">Organization (optional)</span>
                <input className="input" maxLength={160} value={form.organization} onChange={(e) => set("organization", e.target.value)} placeholder="Acme Ltd" />
              </label>
            </div>
            <label className="block">
              <span className="label">Email</span>
              <input className="input" type="email" required autoComplete="email" value={form.email} onChange={(e) => set("email", e.target.value)} placeholder="you@company.com" />
            </label>
            <label className="block">
              <span className="label">Password</span>
              <div className="relative">
                <input
                  className="input pr-10"
                  type={show ? "text" : "password"}
                  required
                  minLength={8}
                  maxLength={128}
                  autoComplete="new-password"
                  value={form.password}
                  onChange={(e) => set("password", e.target.value)}
                  placeholder="At least 8 characters"
                />
                <button type="button" className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-ink-400 hover:text-ink-700" onClick={() => setShow((s) => !s)} aria-label="Toggle password">
                  {show ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </label>
            <label className="block">
              <span className="label">Confirm password</span>
              <input className="input" type={show ? "text" : "password"} required value={form.confirm} onChange={(e) => set("confirm", e.target.value)} placeholder="Repeat your password" />
            </label>
            <button type="submit" className="btn-primary w-full py-2.5" disabled={busy}>
              {busy && <Spinner />} Create account
            </button>
          </form>
          <p className="mt-5 text-center text-sm text-ink-500">
            Already have an account?{" "}
            <Link to="/login" className="font-semibold text-brand-600 hover:text-brand-700">
              Sign in
            </Link>
          </p>
        </div>
      </div>
    </div>
  );
}
