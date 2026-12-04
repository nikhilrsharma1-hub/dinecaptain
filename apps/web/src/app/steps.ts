import { Building2, Cctv, ChefHat, ClipboardCheck, LayoutGrid, Link2, Map, Palette, QrCode, Receipt, Rocket, Sparkles, Users, UtensilsCrossed } from "lucide-react";

export const STEPS: Record<string, { label: string; body: string; icon: typeof Building2; phase?: number }> = {
  profile: { label: "Restaurant profile", body: "Name, type, outlet address and time zone.", icon: Building2 },
  brand: { label: "Brand and look", body: "Your colour and type on the guest app and receipts.", icon: Palette },
  floors: { label: "Floors and tables", body: "Draw your floor plan and number the tables.", icon: LayoutGrid },
  cameras: { label: "Cameras", body: "Connect the CCTV you already have.", icon: Cctv, phase: 5 },
  mapping: { label: "Camera to table mapping", body: "Tell each camera which tables it watches.", icon: Map, phase: 5 },
  staff: { label: "Invite your team", body: "Invite staff, set shifts and who covers each section.", icon: Users },
  menu: { label: "Menu", body: "Dishes, prices, veg marks and modifiers.", icon: UtensilsCrossed },
  kitchen: { label: "Kitchen stations", body: "Route dishes to the right station display.", icon: ChefHat },
  billing: { label: "Billing and GST", body: "GSTIN on bills, how tax and payments work.", icon: Receipt },
  applications: { label: "QR codes and links", body: "Print table codes and your restaurant code, and connect your own domain.", icon: QrCode },
  eoperator: { label: "E-Operator", body: "How fast calls escalate, late-food alerts and notifications.", icon: Sparkles },
  golive: { label: "Go live", body: "A final check, then open for service.", icon: Rocket },
};
export const STEP_ICON_DONE = ClipboardCheck;
export const STEP_ICON_LINK = Link2;

/** Where each available step is done. */
export const STEP_LINK: Record<string, string> = {
  profile: "/app/setup/profile",
  brand: "/app/setup/brand",
  floors: "/app/floor",
  staff: "/app/staff",
  menu: "/app/menu",
  kitchen: "/app/menu?tab=stations",
  cameras: "/app/cameras",
  mapping: "/app/cameras",
  applications: "/app/qr",
  billing: "/app/setup/billing",
  eoperator: "/app/setup/eoperator",
  golive: "/app/setup/golive",
};
