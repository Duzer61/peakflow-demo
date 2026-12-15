import type { components, paths } from "./schema";

const configPath = "/api/v1/auth/registration/config" satisfies keyof paths;

export async function registrationEnabled(): Promise<boolean> {
  const response = await fetch(new URL(configPath, window.location.origin), {
    credentials: "omit",
    cache: "no-store",
  });
  if (!response.ok) return false;
  const config: components["schemas"]["RegistrationConfig"] | null = await response.json();
  return config?.registration_enabled === true;
}
