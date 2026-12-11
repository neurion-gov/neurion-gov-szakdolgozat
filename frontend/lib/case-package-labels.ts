import type { DocumentRole } from "./api";

export const documentRoleLabels: Record<DocumentRole, string> = {
  proposal: "Előterjesztés",
  attachment: "Melléklet",
  decision: "Határozat",
  contract: "Szerződés",
  background: "Egyéb előzmény"
};
