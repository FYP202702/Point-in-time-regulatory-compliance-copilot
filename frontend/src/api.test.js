import * as api from "./api";

beforeEach(() => {
  localStorage.clear();
  global.fetch = jest.fn();
});

afterEach(() => {
  jest.restoreAllMocks();
});

test("adds bearer authentication and serializes ask requests", async () => {
  localStorage.setItem("copilot_auth_token", "test-token");
  global.fetch.mockResolvedValue({
    ok: true,
    json: async () => ({ status: "answered" }),
  });

  await api.askQuestion("What changed?", "2024-03-15");

  const [url, options] = global.fetch.mock.calls[0];
  expect(url).toBe("http://localhost:8000/api/v1/ask");
  expect(options.headers.get("Authorization")).toBe("Bearer test-token");
  expect(options.headers.get("Content-Type")).toBe("application/json");
  expect(JSON.parse(options.body)).toEqual({
    question: "What changed?",
    as_of: "2024-03-15",
  });
});

test("throws the API detail message for failed requests", async () => {
  global.fetch.mockResolvedValue({
    ok: false,
    status: 403,
    statusText: "Forbidden",
    json: async () => ({ detail: "Admin role required" }),
  });

  await expect(api.getAdminOverview()).rejects.toThrow("Admin role required");
});
