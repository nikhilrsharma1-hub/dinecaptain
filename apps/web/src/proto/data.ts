import { rupees } from "@/lib/money";
import type { MenuItem, ModGroup, Staff, Station, Table } from "./types";

/** DEMO DATA: a fictional restaurant for the design prototype. Not real customers or staff. */
export const RESTAURANT = { name: "The Urban Tadka", outlet: "Indiranagar", brand: "#b4441f", gstin: "29ABCDE1234F1Z5", fssai: "11223344556677" };

export const STAFF: Staff[] = [
  { id: "rahul", name: "Rahul Verma", role: "waiter", onDuty: true, lang: "en" },
  { id: "priya", name: "Priya Nair", role: "waiter", onDuty: true, lang: "en" },
  { id: "arjun", name: "Arjun Singh", role: "waiter", onDuty: true, lang: "hi" },
  { id: "vikram", name: "Vikram Rao", role: "captain", onDuty: true, lang: "en" },
  { id: "meera", name: "Meera Iyer", role: "manager", onDuty: true, lang: "en" },
  { id: "sunita", name: "Sunita Devi", role: "cleaner", onDuty: true, lang: "hi" },
  { id: "imran", name: "Chef Imran", role: "chef", onDuty: true, lang: "hi" },
];
export const staffName = (id: string) => STAFF.find((s) => s.id === id)?.name ?? id;
export const firstName = (id: string) => staffName(id).replace("Chef ", "").split(" ")[0];

export const STATIONS: Station[] = [
  { id: "main", name: "Main kitchen", targetMin: 14 },
  { id: "tandoor", name: "Tandoor", targetMin: 10 },
  { id: "bev", name: "Beverages", targetMin: 4 },
  { id: "dessert", name: "Desserts", targetMin: 6 },
];

const t = (id: string, section: Table["section"], seats: number, x: number, y: number, w: number, h: number, primary: string, backup: string, round = false): Table => ({
  id, label: id, section, seats, x, y, w, h, round, primary, backup,
  occupancy: "vacant", guestEstimate: 0, camera: "live", sessionId: null, needsCleaning: false,
});

export const TABLES: Table[] = [
  t("T01", "hall", 4, 70, 110, 130, 92, "rahul", "priya"),
  t("T02", "hall", 2, 240, 110, 108, 92, "rahul", "priya", true),
  t("T03", "hall", 4, 385, 110, 130, 92, "rahul", "priya"),
  t("T04", "hall", 4, 70, 262, 130, 92, "rahul", "arjun"),
  t("T05", "hall", 4, 245, 262, 130, 92, "priya", "rahul"),
  t("T06", "hall", 2, 412, 262, 108, 92, "priya", "rahul", true),
  t("T07", "hall", 6, 70, 414, 180, 100, "rahul", "arjun"),
  t("T08", "hall", 2, 292, 418, 108, 92, "priya", "arjun", true),
  t("T09", "garden", 6, 690, 110, 220, 100, "arjun", "priya"),
  t("T10", "garden", 4, 720, 262, 160, 92, "arjun", "priya"),
  t("T11", "garden", 2, 694, 414, 108, 92, "priya", "arjun", true),
  t("T12", "garden", 2, 818, 414, 108, 92, "arjun", "priya", true),
];

export const MOD_GROUPS: Record<string, ModGroup> = {
  spice: { id: "spice", name: "Spice level", required: true, options: [
    { id: "mild", name: "Mild", price: 0 }, { id: "medium", name: "Medium", price: 0 }, { id: "hot", name: "Hot", price: 0 } ] },
  bread: { id: "bread", name: "Make it", options: [
    { id: "plain", name: "Plain", price: 0 }, { id: "butter", name: "Butter", price: rupees(20) }, { id: "garlic", name: "Garlic", price: rupees(30) } ] },
  addon: { id: "addon", name: "Add on", options: [
    { id: "paneer", name: "Extra paneer", price: rupees(60) }, { id: "cream", name: "Less cream", price: 0 } ] },
  sugar: { id: "sugar", name: "Sweetness", options: [
    { id: "regular", name: "Regular", price: 0 }, { id: "less", name: "Less sugar", price: 0 }, { id: "none", name: "No sugar", price: 0 } ] },
};

const m = (id: string, name: string, hi: string, desc: string, price: number, cat: string, veg: boolean, spice: MenuItem["spice"], station: MenuItem["station"], hue: number, extra: Partial<MenuItem> = {}): MenuItem => ({
  id, name, hi, desc, price: rupees(price), cat, veg, spice, station, hue, allergens: [], available: true, ...extra,
});

export const CATEGORIES = ["Starters", "Mains", "Breads", "Rice", "Drinks", "Desserts"];

export const MENU: MenuItem[] = [
  m("paneer-tikka", "Paneer Tikka", "पनीर टिक्का", "Cottage cheese marinated in hung curd and kashmiri chilli, charred in the tandoor", 320, "Starters", true, 2, "tandoor", 18, { popular: true, allergens: ["Dairy"], mods: ["spice"] }),
  m("hara-kebab", "Hara Bhara Kebab", "हरा भरा कबाब", "Spinach, green peas and potato patties with mint chutney", 260, "Starters", true, 1, "tandoor", 110),
  m("chicken-65", "Chicken 65", "चिकन 65", "Crisp fried chicken tossed with curry leaves and green chilli", 340, "Starters", false, 3, "main", 8, { mods: ["spice"] }),
  m("murgh-malai", "Murgh Malai Tikka", "मुर्ग मलाई टिक्का", "Chicken thigh in cream, cheese and cardamom marinade", 380, "Starters", false, 0, "tandoor", 36, { allergens: ["Dairy", "Nuts"], popular: true }),
  m("dal-makhani", "Dal Makhani", "दाल मखनी", "Black lentils slow-cooked overnight with butter and cream", 280, "Mains", true, 1, "main", 22, { popular: true, allergens: ["Dairy"], mods: ["addon"] }),
  m("paneer-butter", "Paneer Butter Masala", "पनीर बटर मसाला", "Paneer in a silky tomato, butter and fenugreek gravy", 340, "Mains", true, 1, "main", 14, { allergens: ["Dairy", "Nuts"], mods: ["spice", "addon"] }),
  m("butter-chicken", "Butter Chicken", "बटर चिकन", "Tandoori chicken simmered in makhani gravy", 420, "Mains", false, 1, "main", 12, { popular: true, allergens: ["Dairy"], mods: ["spice"] }),
  m("rogan-josh", "Mutton Rogan Josh", "मटन रोगन जोश", "Kashmiri-style slow braised mutton, ratan jot and fennel", 480, "Mains", false, 2, "main", 2, { mods: ["spice"] }),
  m("bhindi", "Bhindi Do Pyaza", "भिंडी दो प्याज़ा", "Okra stir-fried with double onions and amchur", 260, "Mains", true, 2, "main", 95, { available: false }),
  m("naan", "Naan", "नान", "Leavened bread from the tandoor", 70, "Breads", true, 0, "tandoor", 40, { allergens: ["Gluten", "Dairy"], mods: ["bread"] }),
  m("laccha", "Laccha Paratha", "लच्छा पराठा", "Flaky layered whole-wheat bread", 80, "Breads", true, 0, "tandoor", 34, { allergens: ["Gluten"] }),
  m("roti", "Tandoori Roti", "तंदूरी रोटी", "Whole-wheat bread, light and smoky", 40, "Breads", true, 0, "tandoor", 30, { allergens: ["Gluten"] }),
  m("jeera-rice", "Jeera Rice", "जीरा राइस", "Basmati tempered with cumin and ghee", 190, "Rice", true, 0, "main", 48),
  m("veg-biryani", "Subz Dum Biryani", "सब्ज़ दम बिरयानी", "Basmati and seasonal vegetables sealed and cooked dum style", 340, "Rice", true, 2, "main", 32, { allergens: ["Dairy", "Nuts"] }),
  m("lime-soda", "Fresh Lime Soda", "फ्रेश लाइम सोडा", "Sweet, salted or mixed", 120, "Drinks", true, 0, "bev", 75, { mods: ["sugar"] }),
  m("masala-chaas", "Masala Chaas", "मसाला छाछ", "Spiced buttermilk with roasted cumin and mint", 110, "Drinks", true, 0, "bev", 140, { allergens: ["Dairy"] }),
  m("mango-lassi", "Mango Lassi", "मैंगो लस्सी", "Alphonso pulp churned with curd", 160, "Drinks", true, 0, "bev", 38, { allergens: ["Dairy"], popular: true, mods: ["sugar"] }),
  m("gulab-jamun", "Gulab Jamun", "गुलाब जामुन", "Two warm khoya dumplings in rose-cardamom syrup", 150, "Desserts", true, 0, "dessert", 20, { allergens: ["Dairy", "Gluten"] }),
  m("rasmalai", "Rasmalai", "रसमलाई", "Chenna discs in saffron milk with pistachio", 180, "Desserts", true, 0, "dessert", 45, { allergens: ["Dairy", "Nuts"] }),
];
export const menuItem = (id: string) => MENU.find((i) => i.id === id)!;
