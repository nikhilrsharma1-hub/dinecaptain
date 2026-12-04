import { describe, expect, it } from "vitest";
import type { KdsTicket } from "@/app/api";
import { pageCss, ticketHtml } from "./print";

const ticket: KdsTicket = {
  order_id: "o1", number: 42, table_label: "T07", takeaway: false, contact_name: null, pickup_at: null, source: "guest",
  note: "Less oil", allergy_note: "Peanuts <severe>", created_at: "2026-12-04T13:00:00Z", status: "new", prep_minutes: 12,
  items: [{ id: "i1", name: "Paneer <b>tikka</b>", diet: "veg", qty: 2, modifiers: [{ name: "Extra spicy" }], note: "no onion", status: "queued",
    station_name: "Tandoor", prep_minutes: 12, started_at: null, ready_at: null }] as unknown as KdsTicket["items"],
};

describe("kitchen ticket", () => {
  it("shows table, number, allergy and items, and escapes what guests typed", () => {
    const html = ticketHtml(ticket, "Tandoor", "80");
    expect(html).toContain("<h1>T07</h1>") ;
    expect(html).toContain("#42");
    expect(html).toContain("ALLERGY: Peanuts &lt;severe&gt;");
    expect(html).toContain("Paneer &lt;b&gt;tikka&lt;/b&gt;");
    expect(html).not.toContain("<b>tikka</b>");
    expect(html).toContain("Extra spicy");
    expect(html).toContain("2 items");
  });
  it("sizes the page for the roll", () => {
    expect(pageCss("58")).toContain("size: 58mm auto");
    expect(pageCss("80")).toContain("size: 80mm auto");
    expect(pageCss("a4")).toContain("size: A4");
  });
});
