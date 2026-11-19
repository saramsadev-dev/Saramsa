"use client";

import { useEffect, useState } from "react";
import { Mail } from "lucide-react";
import { apiRequest } from "@/lib/apiRequest";
import { endpoints } from "@/lib/endpoints";
import type { ApiUser } from "@/types/api";

type Profile = {
  email?: string;
  firstName?: string;
  lastName?: string;
};

export function GeneralPage() {
  const [profile, setProfile] = useState<Profile>({});
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    (async () => {
      try {
        const me = await apiRequest("get", endpoints.me());
        const payload = me.data as ApiUser;
        setProfile({
          email: payload.email || "",
          firstName: payload.firstName || "",
          lastName: payload.lastName || "",
        });
      } catch {
        setProfile({});
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const fullName = `${profile.firstName || ""} ${profile.lastName || ""}`.trim();

  return (
    <div className="space-y-8">
      <header>
        <h2 className="text-lg font-semibold text-foreground">General</h2>
        <p className="text-sm text-muted-foreground mt-2">Your account details.</p>
      </header>

      <section className="rounded-lg border border-border bg-card">
        <div className="border-b border-border px-6 py-4">
          <h3 className="text-sm font-medium text-foreground">Account</h3>
        </div>
        <div className="px-6 py-5">
          <dl className="grid grid-cols-1 sm:grid-cols-[140px_1fr] gap-x-6 gap-y-5 text-sm">
            <dt className="text-muted-foreground">Email</dt>
            <dd className="flex items-center gap-2 text-foreground">
              <Mail className="h-4 w-4 text-muted-foreground" />
              <span className="font-medium">{loading ? "…" : profile.email || "—"}</span>
            </dd>
            {fullName && (
              <>
                <dt className="text-muted-foreground">Name</dt>
                <dd className="text-foreground font-medium">{fullName}</dd>
              </>
            )}
          </dl>
        </div>
      </section>
    </div>
  );
}
