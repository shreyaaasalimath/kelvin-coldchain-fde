"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, setSession, type User } from "@/lib/api";
import { errMsg } from "@/lib/types";
import { ErrorBox } from "@/components/ui";

type DevUser = { username: string; tenant: string; roles: string[]; name: string };

export default function Login() {
  const [users, setUsers] = useState<DevUser[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const router = useRouter();
  useEffect(() => { api<DevUser[]>("/auth/dev-users").then(setUsers).catch((e) => setErr(errMsg(e))); }, []);
  async function login(username: string) {
    try {
      const r = await api<{ access_token: string; user: User }>("/auth/dev-login", { method: "POST", body: JSON.stringify({ username }) });
      setSession(r.access_token, r.user);
      const me = await api<User>("/me");
      setSession(r.access_token, me);
      router.push("/dashboard");
    } catch (e) { setErr(errMsg(e)); }
  }
  return (
    <div className="mx-auto mt-20 max-w-xl space-y-4">
      <h1 className="text-3xl font-bold text-ink">❄ Kelvin</h1>
      <p className="text-slate-600">Cold-chain temperature-excursion disposition. Development sign-in with <b>simulated</b> users from two fictional customers. Production deployments use the customer&apos;s OIDC identity provider.</p>
      <ErrorBox error={err} />
      <div className="card divide-y">
        {users.map((u) => (
          <button key={u.username} onClick={() => login(u.username)} className="flex w-full items-center justify-between px-2 py-3 text-left hover:bg-slate-50">
            <span><b>{u.name}</b> <span className="text-slate-500">· {u.username}</span></span>
            <span className="text-xs text-slate-500">{u.tenant} · {u.roles.join(", ")}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
