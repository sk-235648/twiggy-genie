"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { api, ApiError, messageOf, type Profile, type ProfileUpdate, whenSessionEnds } from "./api";
import { forgetUser, onAccountChange } from "./browser-state";

interface Session {
  profile: Profile;
  /** Goes up with every change of the profile. An order preview from before is then outdated. */
  profileChanges: number;
  updateProfile: (changes: ProfileUpdate) => Promise<void>;
  logout: () => Promise<void>;
}

const SessionContext = createContext<Session | null>(null);

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error("useSession needs a SessionProvider");
  return session;
}

/** A complete page load, so that nothing of this user stays in memory. */
export const goTo = (path: string) => window.location.replace(path);

export function SessionProvider({ children, loading, failed }: {
  children: React.ReactNode;
  loading: React.ReactNode;
  failed: (message: string, retry: () => void) => React.ReactNode;
}) {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [profileChanges, setProfileChanges] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api.profile().then(
      (loaded) => {
        // From now on there is a session that can end. The draft stays for the same user. Another
        // one gets neither it nor the conversation.
        whenSessionEnds(() => goTo("/login?expired"));
        setProfile(loaded);
        setError(null);
      },
      // Without a session, the login page is already loading.
      (reason: unknown) => {
        if (!(reason instanceof ApiError && reason.status === 401)) setError(messageOf(reason));
      },
    );
  }, []);

  useEffect(() => {
    whenSessionEnds(() => goTo("/login"));
    load();
    return onAccountChange(() => window.location.reload());
  }, [load]);

  const updateProfile = useCallback(async (changes: ProfileUpdate) => {
    setProfile(await api.updateProfile(changes));
    setProfileChanges((count) => count + 1);
  }, []);

  const logout = useCallback(async () => {
    await api.logout();
    forgetUser();
    goTo("/login");
  }, []);

  const session = useMemo(
    () => profile && { profile, profileChanges, updateProfile, logout },
    [profile, profileChanges, updateProfile, logout],
  );
  if (session) return <SessionContext value={session}>{children}</SessionContext>;
  return error ? failed(error, load) : loading;
}
