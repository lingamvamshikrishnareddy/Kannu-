import { useQuery } from "@tanstack/react-query";
import { createContext, useContext } from "react";
import { can as allowed, type Catalog, type Me, type Role } from "../../shared/types";
import { api } from "./api";

export const Session = createContext<Me | null>(null);
export function useMe() {
  const me = useContext(Session)!;
  return { ...me, tz: me.organization.timezone, can: (role: Role) => allowed(me.user.role, role) };
}
export const useCatalog = () =>
  useQuery({ queryKey: ["catalog"], queryFn: () => api<Catalog>("/catalog"), staleTime: Infinity });
