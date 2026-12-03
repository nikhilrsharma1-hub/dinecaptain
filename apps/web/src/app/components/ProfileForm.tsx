import { Alert, Button, Field, Input, Select, Spinner } from "@/ui";
import { api, RESTAURANT_TYPES, type Outlet, type Tenant } from "../api";
import { useForm } from "../useForm";

const ZONES = ["Asia/Kolkata", "Asia/Dubai", "Asia/Singapore", "Asia/Kathmandu", "Asia/Colombo", "Europe/London"];

export function ProfileForm({ tenant, outlet, submitLabel, onSaved }: { tenant: Tenant; outlet: Outlet; submitLabel: string; onSaved: () => Promise<void> | void }) {
  const f = useForm({
    name: tenant.name,
    restaurant_type: tenant.restaurant_type ?? "",
    outlet_name: outlet.name,
    address: outlet.address ?? "",
    timezone: outlet.timezone,
  });
  const onSubmit = f.submit(
    async (v) => {
      await api("/tenant", { method: "PATCH", body: { name: v.name, restaurant_type: v.restaurant_type || null } });
      await api(`/outlets/${outlet.id}`, { method: "PATCH", body: { name: v.outlet_name, address: v.address || null, timezone: v.timezone } }).catch((e) => {
        if (e.fields?.name) e.fields = { outlet_name: e.fields.name };
        throw e;
      });
      await onSaved();
    },
    (v) => ({
      name: v.name.trim().length >= 2 ? undefined : "Enter your restaurant's name.",
      outlet_name: v.outlet_name.trim() ? undefined : "Name this outlet, e.g. its area.",
    }),
  );
  return (
    <form onSubmit={onSubmit} noValidate className="grid gap-5">
      {f.formError && <Alert title={f.formError} />}
      <div className="grid gap-5 md:grid-cols-2">
        <Field label="Restaurant name" name="name" error={f.errors.name}>
          {(p) => <Input {...p} value={f.values.name} onChange={(e) => f.set("name", e.target.value)} />}
        </Field>
        <Field label="Type of restaurant" name="restaurant_type" optional>
          {(p) => (
            <Select {...p} value={f.values.restaurant_type} onChange={(e) => f.set("restaurant_type", e.target.value)}>
              <option value="">Choose one</option>
              {RESTAURANT_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
            </Select>
          )}
        </Field>
      </div>
      <div className="grid gap-5 md:grid-cols-2">
        <Field label="Outlet name" name="outlet_name" error={f.errors.outlet_name} hint="Useful once you have more than one location.">
          {(p) => <Input {...p} value={f.values.outlet_name} onChange={(e) => f.set("outlet_name", e.target.value)} />}
        </Field>
        <Field label="Time zone" name="timezone">
          {(p) => (
            <Select {...p} value={f.values.timezone} onChange={(e) => f.set("timezone", e.target.value)}>
              {ZONES.map((z) => <option key={z} value={z}>{z.replace("_", " ")}</option>)}
            </Select>
          )}
        </Field>
      </div>
      <Field label="Outlet address" name="address" optional>
        {(p) => <Input {...p} autoComplete="street-address" value={f.values.address} onChange={(e) => f.set("address", e.target.value)} placeholder="Street, area, city" />}
      </Field>
      <div className="flex justify-end">
        <Button type="submit" size="lg" disabled={f.busy} icon={f.busy ? <Spinner /> : undefined}>{submitLabel}</Button>
      </div>
    </form>
  );
}
