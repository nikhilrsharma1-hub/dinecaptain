import { describe, expect, it } from "vitest";
import { useSession } from "@/app/session";
import { tr } from "./i18n";

const me = (language: "en" | "hi") => ({ user: { id: "u", email: "a@b.c", full_name: "A", language }, workspaces: [], active: null });

describe("staff screens in Hindi", () => {
  it("translates known labels for Hindi users and leaves English users alone", () => {
    useSession.setState({ me: me("hi") } as never);
    expect(tr("Tasks")).toBe("काम");
    expect(tr("Food ready to serve")).toBe("खाना परोसने के लिए तैयार");
    expect(tr("Paneer tikka")).toBe("Paneer tikka"); // dish names stay as typed
    useSession.setState({ me: me("en") } as never);
    expect(tr("Tasks")).toBe("Tasks");
  });
});
