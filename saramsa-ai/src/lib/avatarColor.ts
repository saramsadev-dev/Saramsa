/** Light fills for initials avatars; the initials are dark (zinc-950) on every one. */
export const AVATAR_COLORS = ['#f4f4f5', '#a5b4fc', '#86efac', '#fca5a5', '#fcd34d', '#93c5fd', '#f9a8d4', '#5eead4'];

/** One colour per user, from the user id, so a person looks the same in every member list. */
export function avatarColor(userId: string): string {
  let hash = 0;
  for (let i = 0; i < userId.length; i++) hash = (hash * 31 + userId.charCodeAt(i)) >>> 0;
  return AVATAR_COLORS[hash % AVATAR_COLORS.length];
}
