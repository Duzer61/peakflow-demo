export class ApiError extends Error {
  constructor(
    public code: string,
    public retry?: string | null,
    public commentCodepoints?: number | null,
  ) {
    super(code);
  }
}
