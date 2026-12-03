export const ONLINE_MATCH_RECOVERY_KEY = "sokoban.onlineMatchRecovery.v1";

export type OnlineMatchRecoveryPhase = "cocreation" | "challenge_waiting";

export interface OnlineMatchRecoveryController {
  save(snapshotJson: string): void;
  load(): string;
  clear(): void;
  isActive(): boolean;
  destroy(): void;
}

export interface OnlineMatchRecoveryOptions {
  win?: Window;
}

function isValidRecoverySnapshot(raw: string): boolean {
  const trimmed = raw.trim();
  if (!trimmed) {
    return false;
  }
  try {
    const parsed = JSON.parse(trimmed) as {
      matchId?: unknown;
      playerToken?: unknown;
      phase?: unknown;
    } | null;
    if (!parsed || typeof parsed !== "object") {
      return false;
    }
    if (
      typeof parsed.matchId !== "string" ||
      !parsed.matchId.trim() ||
      typeof parsed.playerToken !== "string" ||
      !parsed.playerToken.trim()
    ) {
      return false;
    }
    return (
      parsed.phase === "cocreation" || parsed.phase === "challenge_waiting"
    );
  } catch {
    return false;
  }
}

function getSessionStorage(win: Window): Storage | null {
  try {
    return win.sessionStorage ?? null;
  } catch (err) {
    console.warn("Unable to access sessionStorage for match recovery.", err);
    return null;
  }
}

/**
 * Persists active online match snapshots in sessionStorage and guards against
 * accidental page reloads while a player is in co-creation or challenge waiting.
 */
export function createOnlineMatchRecovery({
  win = window,
}: OnlineMatchRecoveryOptions = {}): OnlineMatchRecoveryController {
  const abortController = new AbortController();
  let active = false;

  function clear(): void {
    active = false;
    const storage = getSessionStorage(win);
    if (!storage) return;
    try {
      storage.removeItem(ONLINE_MATCH_RECOVERY_KEY);
    } catch (err) {
      console.warn("Unable to clear match recovery snapshot.", err);
    }
  }

  function load(): string {
    const storage = getSessionStorage(win);
    if (!storage) {
      active = false;
      return "";
    }
    let raw = "";
    try {
      raw = storage.getItem(ONLINE_MATCH_RECOVERY_KEY) || "";
    } catch (err) {
      console.warn("Unable to read match recovery snapshot.", err);
      active = false;
      return "";
    }
    if (!raw || !isValidRecoverySnapshot(raw)) {
      if (raw) {
        clear();
      } else {
        active = false;
      }
      return "";
    }
    active = true;
    return raw;
  }

  function save(snapshotJson: string): void {
    const raw = typeof snapshotJson === "string" ? snapshotJson.trim() : "";
    if (!raw || !isValidRecoverySnapshot(raw)) {
      clear();
      return;
    }
    const storage = getSessionStorage(win);
    if (storage) {
      try {
        storage.setItem(ONLINE_MATCH_RECOVERY_KEY, raw);
      } catch (err) {
        console.warn("Unable to store match recovery snapshot.", err);
      }
    }
    active = true;
  }

  // Restore active guard state immediately on page load so reloads remain protected
  // until Unity either resumes or explicitly clears the snapshot.
  load();

  win.addEventListener(
    "beforeunload",
    (event) => {
      if (!active) return;
      event.preventDefault();
      event.returnValue = "";
    },
    { signal: abortController.signal },
  );

  return {
    save,
    load,
    clear,
    isActive: () => active,
    destroy(): void {
      abortController.abort();
    },
  };
}
