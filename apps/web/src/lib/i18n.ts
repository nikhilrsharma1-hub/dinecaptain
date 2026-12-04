/** Hindi for the staff screens (waiter app and kitchen display). A person picks their language in Account settings.
 *
 * Strings are looked up by their English text, so a missing translation simply shows English. Guest-facing and
 * management screens stay in English for now; dish names are shown as the restaurant typed them.
 */
import { useSession } from "@/app/session";

const HI: Record<string, string> = {
  // Tabs, headings, buttons
  Tasks: "काम", Tables: "टेबल", Order: "ऑर्डर", Floor: "फ़्लोर", Stock: "स्टॉक", "All-day": "पूरे दिन",
  "Take an order": "ऑर्डर लें", "Take order": "ऑर्डर लें", "Find a dish": "डिश खोजें", "No dishes match.": "कोई डिश नहीं मिली।",
  "Send to kitchen": "किचन भेजें", "Note for the kitchen": "किचन के लिए नोट", Allergies: "एलर्जी",
  Cancel: "रद्द करें", Done: "हो गया", Take: "लें", "I'm on it": "मैं देख रहा हूँ", "Close table": "टेबल बंद करें",
  "Seat guests": "मेहमान बैठाएँ", "Left to pay": "बाकी भुगतान", "All clear": "सब ठीक", "Nothing waiting": "कुछ बाकी नहीं",
  "Being handled by the team": "टीम देख रही है", "In progress": "चल रहा है", "Tables seated": "बैठी टेबल",
  "Seated, nothing ordered yet.": "बैठे हैं, अभी ऑर्डर नहीं।", "Open the management view": "मैनेजमेंट खोलें",
  "On duty": "ड्यूटी पर", "On break": "ब्रेक पर", Off: "छुट्टी", Table: "टेबल",
  // Kitchen
  "No open tickets": "कोई टिकट बाकी नहीं", "Still to cook, all tickets": "अभी बनाना है, सभी टिकट", New: "नया",
  "Start all": "सब शुरू करें", "Mark all ready": "सब तैयार", Kitchen: "किचन", Cooking: "बन रहा है", Ready: "तैयार",
  "Print new tickets automatically": "नए टिकट अपने आप प्रिंट करें", Paper: "कागज़", Print: "प्रिंट",
  "Guest phone": "मेहमान का फ़ोन", Waiter: "वेटर", "Guest request": "मेहमान का अनुरोध",
  // Task kinds
  "Call waiter": "वेटर को बुलाया", Water: "पानी", "Bill requested": "बिल माँगा", "Food ready to serve": "खाना परोसने के लिए तैयार",
  "Reset table": "टेबल साफ़ करें", "Guests seated, not greeted": "मेहमान बैठे, स्वागत नहीं हुआ",
  Attended: "देख लिया", "Water served": "पानी दे दिया", "Bill delivered": "बिल दे दिया", Served: "परोस दिया",
  "Table is ready": "टेबल तैयार है", Greeted: "स्वागत किया",
  // Table and dish states
  Free: "खाली", Seated: "बैठे हैं", Dining: "खाना चल रहा है", "Needs attention": "ध्यान दें", "Needs reset": "साफ़ करनी है",
  Received: "मिल गया", Preparing: "बन रहा है", Cancelled: "रद्द",
  "Reminder in": "याद दिलाएगा", "Goes to backup in": "बैकअप को जाएगा", "Goes to captain in": "कैप्टन को जाएगा",
};

/** Translate one English string for the signed-in person's language. */
export function tr(text: string): string {
  const lang = useSession.getState().me?.user.language;
  return lang === "hi" ? (HI[text] ?? text) : text;
}
