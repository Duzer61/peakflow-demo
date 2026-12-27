import type { components } from "./schema";
import { createApiClient } from "./client";
import { captchaToken } from "./captcha";
import constraints from "./constraints.json";

type Schemas = components["schemas"];
export type Session = Schemas["SessionState"];
export type Flow = Schemas["FlowState"];
export type Permit = Schemas["OperationPermit"];
export type Kind = Schemas["OperationPermitRequest"]["kind"];
export { ApiError } from "./errors";
import { ApiError } from "./errors";
export class UnknownOperation extends Error {
  constructor(public operation: Permit) {
    super("operation_unknown");
  }
}

export async function unwrap<T>(
  promise: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const result = await promise;
  if (result.error || result.data === undefined) {
    const code =
      typeof result.error === "object" &&
      result.error !== null &&
      "code" in result.error
        ? String(result.error.code)
        : "internal_error";
    throw new ApiError(code, result.response.headers.get("Retry-After"),
      typeof result.error === "object" && result.error !== null && "comment_codepoints" in result.error
        && typeof result.error.comment_codepoints === "number" ? result.error.comment_codepoints : null);
  }
  return result.data;
}

export function authApi(
  csrf: () => string,
  unknown: (operation: Permit) => void,
  accountId: string | null,
) {
  const client = createApiClient((input, init) =>
    globalThis.fetch(input, init),
  );
  const headers = () => ({ "X-CSRF-Token": csrf() });
  async function mutation<T>(
    kind: Kind,
    target: string | null,
    send: (operation: Permit) => Promise<T>,
    expectedAccountId: string | null = null,
  ): Promise<T> {
    const operation = await unwrap(
      client.POST("/api/v1/operations/permits", {
        params: { header: headers() },
        body: { kind, target_id: target, expected_account_id: expectedAccountId },
      }),
    );
    try {
      const result = await send(operation);
      if (["measurement_create", "measurement_update", "measurement_delete", "comparison_update"].includes(kind)) {
        if (typeof result !== "object" || result === null || !("state" in result) || result.state !== "committed" ||
          !("operation_id" in result) || result.operation_id !== operation.operation_id) throw new Error("invalid operation response");
      }
      return result;
    } catch (error) {
      if (
        !(error instanceof ApiError) ||
        error.code === "internal_error" ||
        error.code === "operation_in_progress" ||
        error.code === "storage_unavailable"
      ) {
        unknown(operation);
        throw new UnknownOperation(operation);
      }
      throw error;
    }
  }
  function accountMutation<T>(
    kind: Kind, target: string | null, send: (operation: Permit) => Promise<T>,
  ): Promise<T> {
    return mutation(kind, target, send, accountId);
  }
  async function captchaMutation<T>(
    kind: Kind, target: string | null,
    send: (operation: Permit, captcha: { token: string | null }) => Promise<T>,
    expectedAccountId: string | null = null,
  ): Promise<T> {
    const config = await unwrap(client.GET("/api/v1/auth/captcha"));
    const token = await captchaToken(config);
    return mutation(kind, target, operation => send(operation, { token }), expectedAccountId);
  }
  return {
    reportCurrent: () => unwrap(client.GET("/api/v1/reports/current")),
    report: (id: string) => unwrap(client.GET("/api/v1/reports/{report_id}", {params:{path:{report_id:id}}})),
    createReport: (parameters: Omit<Schemas["ReportRequest"],"operation">) => accountMutation("report_create", null, operation =>
      unwrap(client.POST("/api/v1/reports", {params:{header:headers()},body:{...parameters,operation}}))),
    acknowledgeReport: (id: string) => unwrap(client.POST("/api/v1/reports/{report_id}/downloaded", {
      params: {header: headers(),path: {report_id:id}},
    })),
    downloadReport: async (id: string, signal: AbortSignal) => {
      const result = await client.GET("/api/v1/reports/{report_id}/file", {params:{path:{report_id:id}},parseAs:"blob",signal});
      const blob = await unwrap(Promise.resolve(result));
      const disposition = result.response.headers.get("Content-Disposition");
      const fileTimestamp = /^attachment; filename="peakflow-report_([0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{2}-[0-9]{2}-[0-9]{2})\.pdf"$/.exec(disposition ?? "")?.[1];
      if (!fileTimestamp) throw new ApiError("internal_error");
      return { blob, fileTimestamp };
    },
    today: (timezone: string) => unwrap(client.POST("/api/v1/diary/today", {
      params: { header: headers() }, body: { timezone },
    })),
    overview: (range: Schemas["OverviewRequest"]) => unwrap(client.POST("/api/v1/diary/overview", {
      params: { header: headers() }, body: range,
    })),
    history: (cursor: string) => unwrap(client.POST("/api/v1/diary/history", {
      params: { header: headers() }, body: { cursor },
    })),
    measurement: (id: string, timezone: string) => unwrap(client.GET("/api/v1/measurements/{measurement_id}", {
      params: { path: { measurement_id: id }, query: {timezone} },
    })),
    createMeasurement: (measurement: Schemas["MeasurementInput"], undo_deletion_id: string | null = null) =>
      accountMutation("measurement_create", null, operation => unwrap(client.POST("/api/v1/measurements", {
        params: { header: headers() }, body: { measurement, operation, undo_deletion_id },
      }))),
    updateMeasurement: (id: string, expected_revision: number, measurement: Schemas["MeasurementInput"]) =>
      accountMutation("measurement_update", id, operation => unwrap(client.PUT("/api/v1/measurements/{measurement_id}", {
        params: { header: headers(), path: { measurement_id: id } }, body: { measurement, expected_revision, operation },
      }))),
    deleteMeasurement: (id: string, expected_revision: number) => accountMutation("measurement_delete", id, operation =>
      unwrap(client.DELETE("/api/v1/measurements/{measurement_id}", {
        params: { header: headers(), path: { measurement_id: id } }, body: { expected_revision, operation },
      }))),
    comparison: (timezone: string) => unwrap(client.GET("/api/v1/comparison", {params:{query:{timezone}}})),
    previewComparison: (expected_revision: number, settings: Schemas["ComparisonSettings"], timezone: string) =>
      unwrap(client.POST("/api/v1/comparison/preview", { params: { header: headers() }, body: { expected_revision, settings, timezone } })),
    applyComparison: (preview: Schemas["ComparisonPreview"], settings: Schemas["ComparisonSettings"], timezone: string) =>
      accountMutation("comparison_update", null, operation => unwrap(client.PUT("/api/v1/comparison", {
        params: { header: headers() }, body: { expected_revision: preview.expected_revision, confirmation: preview.confirmation, settings, timezone, operation },
      }))),
    session: () => unwrap(client.GET("/api/v1/session")),
    operation: (id: string) =>
      unwrap(
        client.GET("/api/v1/operations/{operation_id}", {
          params: { path: { operation_id: id } },
        }),
      ),
    flow: (id: string) =>
      unwrap(
        client.GET("/api/v1/auth/flows/{flow_id}", {
          params: { path: { flow_id: id } },
        }),
      ),
    login: (email: string, password: string) =>
      captchaMutation("login", null, (operation, captcha) =>
        unwrap(
          client.POST("/api/v1/auth/login", {
            params: { header: headers() },
            body: { email, password, captcha, operation },
          }),
        ),
      ),
    register: (
      email: string,
      password: string,
      name: string | null,
      tab_id: string,
      confirmation: Pick<Schemas["RegistrationConfirmation"], "terms_accepted" | "data_consent_given">,
    ) =>
      captchaMutation("flow_start", null, (operation, captcha) =>
        unwrap(
          client.POST("/api/v1/auth/registration", {
            params: { header: headers() },
            body: {
              email, password, name, tab_id, captcha, operation,
              confirmation: { ...confirmation, ...constraints.registrationDocuments },
            },
          }),
        ),
      ),
    recovery: (email: string, tab_id: string) =>
      captchaMutation("flow_start", null, (operation, captcha) =>
        unwrap(
          client.POST("/api/v1/auth/recovery", {
            params: { header: headers() },
            body: { email, tab_id, captcha, operation },
          }),
        ),
      ),
    emailChange: (
      new_email: string,
      current_password: string,
      tab_id: string,
    ) =>
      captchaMutation("flow_start", null, (operation, captcha) =>
        unwrap(
          client.POST("/api/v1/auth/email-change", {
            params: { header: headers() },
            body: { new_email, current_password, tab_id, captcha, operation },
          }),
        ),
        accountId,
      ),
    verify: (id: string, recipient: "primary" | "old" | "new", code: string) =>
      mutation("flow_verify", id, (operation) =>
        unwrap(
          client.POST("/api/v1/auth/flows/{flow_id}/verify", {
            params: { header: headers(), path: { flow_id: id } },
            body: { recipient, code, operation },
          }),
        ),
      ),
    resend: (id: string, recipient: "primary" | "old" | "new") =>
      captchaMutation("flow_resend", id, (operation, captcha) =>
        unwrap(
          client.POST("/api/v1/auth/flows/{flow_id}/resend", {
            params: { header: headers(), path: { flow_id: id } },
            body: { recipient, captcha, operation },
          }),
        ),
      ),
    address: (id: string, email: string) =>
      captchaMutation("flow_address_change", id, (operation, captcha) =>
        unwrap(
          client.POST("/api/v1/auth/flows/{flow_id}/address", {
            params: { header: headers(), path: { flow_id: id } },
            body: { email, captcha, operation },
          }),
        ),
      ),
    cancel: (id: string) =>
      mutation("flow_cancel", id, (operation) =>
        unwrap(
          client.POST("/api/v1/auth/flows/{flow_id}/cancel", {
            params: { header: headers(), path: { flow_id: id } },
            body: { operation },
          }),
        ),
      ),
    complete: (id: string, new_password: string) =>
      mutation("flow_complete", id, (operation) =>
        unwrap(
          client.POST("/api/v1/auth/flows/{flow_id}/password", {
            params: { header: headers(), path: { flow_id: id } },
            body: { new_password, operation },
          }),
        ),
      ),
    password: (current_password: string, new_password: string) =>
      accountMutation("password_change", null, (operation) =>
        unwrap(
          client.POST("/api/v1/account/password", {
            params: { header: headers() },
            body: { current_password, new_password, operation },
          }),
        ),
      ),
    profile: (name: string | null, expected_revision: number) =>
      accountMutation("profile_update", null, (operation) =>
        unwrap(
          client.PATCH("/api/v1/account", {
            params: { header: headers() },
            body: { name, expected_revision, operation },
          }),
        ),
      ),
    deleteAccount: (current_password: string) =>
      accountMutation("account_delete", null, operation => unwrap(client.DELETE("/api/v1/account", {params:{header:headers()},body:{current_password,operation}}))),
    logout: () =>
      accountMutation("logout", null, (operation) =>
        unwrap(
          client.POST("/api/v1/auth/logout", {
            params: { header: headers() },
            body: { operation },
          }),
        ),
      ),
    activity: () =>
      accountMutation("session_activity", null, (operation) =>
        unwrap(
          client.POST("/api/v1/session/activity", {
            params: { header: headers() },
            body: { operation },
          }),
        ),
      ),
  };
}
