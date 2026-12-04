import { describe, expect, it } from "vitest";
import { parseOrder, similarity } from "./voice";

const menu = [{ name: "Paneer tikka" }, { name: "Butter naan" }, { name: "Garlic naan" }, { name: "Dal makhani" }, { name: "Masala chaas" }, { name: "Chicken 65" }];
const said = (t: string) => parseOrder(t, menu);

describe("voice ordering", () => {
  it("reads quantities and dishes", () => {
    const r = said("two paneer tikka and one butter naan");
    expect(r.lines.map((l) => [l.item.name, l.qty])).toEqual([["Paneer tikka", 2], ["Butter naan", 1]]);
    expect(r.missed).toEqual([]);
  });
  it("copes with digits, Hindi numbers and mis-heard names", () => {
    expect(said("3 garlic nan").lines.map((l) => [l.item.name, l.qty])).toEqual([["Garlic naan", 3]]);
    expect(said("do dal makhni aur ek masala chas").lines.map((l) => [l.item.name, l.qty])).toEqual([["Dal makhani", 2], ["Masala chaas", 1]]);
    expect(said("panir tika").lines[0].item.name).toBe("Paneer tikka");
  });
  it("adds repeats together and reports what it didn't understand", () => {
    const r = said("one butter naan two butter naan and one pizza");
    expect(r.lines.map((l) => [l.item.name, l.qty])).toEqual([["Butter naan", 3]]);
    expect(r.missed).toEqual(["pizza"]);
  });
  it("similarity is symmetric-ish and bounded", () => {
    expect(similarity("butter naan", "butter naan")).toBe(1);
    expect(similarity("butter naan", "dal makhani")).toBeLessThan(0.3);
  });
});
