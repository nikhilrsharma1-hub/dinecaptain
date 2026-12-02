export type Lang = "en" | "hi";
const dict = {
  tasks: { en: "My tasks", hi: "मेरे काम" },
  tables: { en: "My tables", hi: "मेरी टेबल" },
  order: { en: "New order", hi: "नया ऑर्डर" },
  ack: { en: "Acknowledge", hi: "स्वीकार करें" },
  attended: { en: "Mark attended", hi: "हो गया" },
  served: { en: "Picked up and served", hi: "उठाया और परोसा" },
  reset: { en: "Table is reset", hi: "टेबल तैयार है" },
  onDuty: { en: "On duty", hi: "ड्यूटी पर" },
  onBreak: { en: "On break", hi: "ब्रेक पर" },
  allClear: { en: "All clear", hi: "सब ठीक है" },
  allClearSub: { en: "New requests for your tables appear here with sound and vibration.", hi: "आपकी टेबलों के नए अनुरोध यहाँ आवाज़ और कंपन के साथ आएंगे।" },
  waiting: { en: "waiting", hi: "इंतज़ार" },
  remindIn: { en: "Reminder in", hi: "रिमाइंडर" },
  backupIn: { en: "Goes to backup in", hi: "बैकअप को" },
  table: { en: "Table", hi: "टेबल" },
  gesture: { en: "Guest raised a hand", hi: "मेहमान ने हाथ उठाया" },
  assist: { en: "Guest called for you", hi: "मेहमान ने बुलाया" },
  water: { en: "Water requested", hi: "पानी चाहिए" },
  bill: { en: "Bill requested", hi: "बिल चाहिए" },
  pickup: { en: "Food ready at pass", hi: "खाना तैयार है" },
  cleaning: { en: "Clear and reset", hi: "टेबल साफ़ करें" },
  greeting: { en: "Greet new guests", hi: "मेहमानों का स्वागत करें" },
  done: { en: "Done today", hi: "आज पूरे" },
  send: { en: "Send to kitchen", hi: "किचन भेजें" },
} as const;
export type Key = keyof typeof dict;
export const tr = (k: Key, l: Lang) => dict[k][l];
