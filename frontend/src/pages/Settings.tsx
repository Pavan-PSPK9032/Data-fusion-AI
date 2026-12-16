import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { KeyRound, User as UserIcon, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { api } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { PageHeader } from "../components/Layout";
import { Card, Spinner } from "../components/ui";
import { formatDate } from "../lib/utils";

export default function Settings() {
  const { user, setUser } = useAuth();
  const [fullName, setFullName] = useState(user?.full_name || "");
  const [organization, setOrganization] = useState(user?.organization || "");
  const [savingProfile, setSavingProfile] = useState(false);
  const [currentPw, setCurrentPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [confirmPw, setConfirmPw] = useState("");
  const [savingPw, setSavingPw] = useState(false);

  const healthQ = useQuery({
    queryKey: ["health"],
    queryFn: async () => {
      const res = await fetch("/api/health");
      if (!res.ok) throw new Error("Health check failed");
      return res.json();
    },
  });

  const saveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingProfile(true);
    try {
      const updated = await api.updateMe({ full_name: fullName.trim(), organization: organization.trim() });
      setUser(updated);
      toast.success("Profile updated.");
    } catch (err: any) {
      toast.error(err.message || "Could not update profile.");
    } finally {
      setSavingProfile(false);
    }
  };

  const changePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (newPw.length < 8) {
      toast.error("The new password must be at least 8 characters.");
      return;
    }
    if (newPw !== confirmPw) {
      toast.error("The new passwords do not match.");
      return;
    }
    setSavingPw(true);
    try {
      const res = await api.changePassword({ current_password: currentPw, new_password: newPw });
      toast.success(res.message || "Password changed.");
      setCurrentPw("");
      setNewPw("");
      setConfirmPw("");
    } catch (err: any) {
      toast.error(err.message || "Could not change the password.");
    } finally {
      setSavingPw(false);
    }
  };

  return (
    <div>
      <PageHeader title="Profile & Settings" description="Manage your profile, password and view your account details." />

      <div className="grid gap-5 lg:grid-cols-3">
        <Card className="p-5">
          <div className="mb-4 flex items-center gap-2 text-sm font-semibold text-ink-900"><UserIcon className="h-4 w-4 text-brand-600" /> Profile</div>
          <form onSubmit={saveProfile} className="space-y-3">
            <label className="block">
              <span className="label">Full name</span>
              <input className="input" value={fullName} onChange={(e) => setFullName(e.target.value)} required maxLength={160} />
            </label>
            <label className="block">
              <span className="label">Organization</span>
              <input className="input" value={organization} onChange={(e) => setOrganization(e.target.value)} maxLength={160} />
            </label>
            <label className="block">
              <span className="label">Email</span>
              <input className="input" value={user?.email || ""} disabled />
            </label>
            <button type="submit" className="btn-primary" disabled={savingProfile}>
              {savingProfile && <Spinner />} Save profile
            </button>
          </form>
        </Card>

        <Card className="p-5">
          <div className="mb-4 flex items-center gap-2 text-sm font-semibold text-ink-900"><KeyRound className="h-4 w-4 text-brand-600" /> Change password</div>
          <form onSubmit={changePassword} className="space-y-3">
            <label className="block">
              <span className="label">Current password</span>
              <input className="input" type="password" autoComplete="current-password" required value={currentPw} onChange={(e) => setCurrentPw(e.target.value)} />
            </label>
            <label className="block">
              <span className="label">New password</span>
              <input className="input" type="password" autoComplete="new-password" required minLength={8} value={newPw} onChange={(e) => setNewPw(e.target.value)} placeholder="At least 8 characters" />
            </label>
            <label className="block">
              <span className="label">Confirm new password</span>
              <input className="input" type="password" autoComplete="new-password" required value={confirmPw} onChange={(e) => setConfirmPw(e.target.value)} />
            </label>
            <button type="submit" className="btn-primary" disabled={savingPw}>
              {savingPw && <Spinner />} Change password
            </button>
          </form>
        </Card>

        <div className="space-y-5">
          <Card className="p-5">
            <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-ink-900"><ShieldCheck className="h-4 w-4 text-brand-600" /> Account</div>
            <dl className="space-y-2 text-sm">
              <div className="flex justify-between gap-2"><dt className="text-ink-400">Role</dt><dd className="font-medium capitalize">{user?.role}</dd></div>
              <div className="flex justify-between gap-2"><dt className="text-ink-400">Status</dt><dd className="font-medium">{user?.is_active ? "Active" : "Deactivated"}</dd></div>
              <div className="flex justify-between gap-2"><dt className="text-ink-400">Member since</dt><dd className="font-medium">{formatDate(user?.created_at, false)}</dd></div>
              <div className="flex justify-between gap-2"><dt className="text-ink-400">Last login</dt><dd className="font-medium">{formatDate(user?.last_login_at)}</dd></div>
            </dl>
          </Card>

          {healthQ.data && (
            <Card className="p-5">
              <div className="mb-3 text-sm font-semibold text-ink-900">Platform</div>
              <dl className="space-y-1.5 text-xs">
                <div className="flex justify-between gap-2"><dt className="text-ink-400">Version</dt><dd className="font-medium">{healthQ.data.version}</dd></div>
                <div className="flex justify-between gap-2"><dt className="text-ink-400">AI provider</dt><dd className="font-medium">{healthQ.data.ai_configured ? "Configured (optional)" : "Not configured — works without it"}</dd></div>
                <div className="flex justify-between gap-2"><dt className="text-ink-400">Storage</dt><dd className="font-medium">{healthQ.data.storage_backend}</dd></div>
                <div className="flex justify-between gap-2"><dt className="text-ink-400">Upload limit</dt><dd className="font-medium">{healthQ.data.max_upload_mb} MB</dd></div>
              </dl>
              <div className="mt-3">
                <div className="mb-1 text-[11px] font-medium text-ink-500">Supported formats</div>
                <div className="flex flex-wrap gap-1">
                  {(healthQ.data.supported_formats || []).map((f: string) => (
                    <span key={f} className="rounded bg-ink-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-ink-600">{f}</span>
                  ))}
                </div>
              </div>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
