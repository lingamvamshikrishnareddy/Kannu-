import { createContext, useContext } from "react";
import { can as allowed, type Me, type Role } from "../../shared/types";

export const Session = createContext<{ me: Me; leave: () => void } | null>(null);
export function useMe() {
  const s = useContext(Session)!;
  return { ...s.me, tz: s.me.organization.timezone, leave: s.leave, can: (r: Role) => allowed(s.me.user.role, r) };
}
export type Stack = {
  Home: { screen?: string } | undefined;
  Alert: { id: string };
  Camera: { id: string; name: string };
  Check: { id: string };
};
