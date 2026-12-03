import { describe, expect, it } from "vitest";
import { parseMenuSheet, toPaise } from "./Menu";

describe("toPaise", () => {
  it("converts rupee text to integer paise without float error", () => {
    expect(toPaise("320")).toBe(32000);
    expect(toPaise("320.5")).toBe(32050);
    expect(toPaise("0.07")).toBe(7);
    expect(toPaise("1,250.00")).toBe(125000);
    expect(toPaise("₹ 19.99")).toBe(1999);
    expect(toPaise("4.35")).toBe(435); // 4.35 * 100 is 434.99999999999994 in floating point
  });
  it("rejects anything that isn't an amount", () => {
    for (const bad of ["", "abc", "12.345", "-5", "1e3", "12.", "."]) expect(toPaise(bad)).toBeNull();
  });
});

describe("parseMenuSheet", () => {
  it("reads CSV with quoted commas, optional columns and diet words", () => {
    const { rows, problems } = parseMenuSheet('Category,Name,Price,Type,Description\nMains,"Dal, tadka",180,Veg,"Yellow dal, ghee"\nMains,Egg curry,220,Egg,\nMains,Fish fry,410.50,Non-veg,');
    expect(problems).toEqual([]);
    expect(rows).toEqual([
      { category: "Mains", name: "Dal, tadka", description: "Yellow dal, ghee", price_paise: 18000, diet: "veg" },
      { category: "Mains", name: "Egg curry", description: "", price_paise: 22000, diet: "egg" },
      { category: "Mains", name: "Fish fry", description: "", price_paise: 41050, diet: "nonveg" },
    ]);
  });
  it("reads rows pasted from a spreadsheet (tabs) with different heading names", () => {
    const { rows } = parseMenuSheet("Section\tDish\tRate\nBreads\tNaan\t60");
    expect(rows).toEqual([{ category: "Breads", name: "Naan", description: "", price_paise: 6000, diet: "veg" }]);
  });
  it("reports bad rows instead of guessing", () => {
    const { rows, problems } = parseMenuSheet("Category,Name,Price\nMains,Dal,free\n,Roti,20\nMains,Rice,90");
    expect(rows.map((r) => r.name)).toEqual(["Rice"]);
    expect(problems).toHaveLength(2);
    expect(parseMenuSheet("Name,Cost\nDal,10").problems[0]).toMatch(/Category, Name and Price/);
  });
});
