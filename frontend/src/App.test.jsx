import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import App from "./App";
import * as api from "./api";

jest.mock("./api");

const coverage = {
  start: "2021-01-01",
  end: "2026-09-01",
  parts: ["1002", "1005", "1024", "1026"],
};

beforeEach(() => {
  jest.clearAllMocks();
  localStorage.clear();
  api.getCoverage.mockResolvedValue(coverage);
  api.getAuthStatus.mockResolvedValue({ enabled: false });
  api.getAuthMe.mockRejectedValue(new Error("not authenticated"));
});

test("shows coverage and submits a dated question", async () => {
  api.askQuestion.mockResolvedValue({
    status: "answered",
    summary: "Answer summary",
    sub_answers: [],
    disclaimer: "Informational only.",
  });

  render(<App />);

  expect(await screen.findByText(/Data covers 2021-01-01/)).toBeInTheDocument();
  fireEvent.change(screen.getByPlaceholderText("Was this practice compliant?"), {
    target: { value: "What did the rule require?" },
  });
  fireEvent.change(screen.getByLabelText(/As of/), {
    target: { value: "2024-03-15" },
  });
  const askButtons = screen.getAllByRole("button", { name: "Ask" });
  fireEvent.click(askButtons.find((button) => button.type === "submit"));

  await waitFor(() =>
    expect(api.askQuestion).toHaveBeenCalledWith(
      "What did the rule require?",
      "2024-03-15",
    ),
  );
});

test("requires a login and stores the session token", async () => {
  api.getAuthStatus.mockResolvedValue({ enabled: true });
  api.getAuthMe
    .mockRejectedValueOnce(new Error("not authenticated"))
    .mockResolvedValueOnce({
      authenticated: true,
      username: "tony",
      role: "admin",
    });
  api.login.mockResolvedValue({ access_token: "test-token" });

  render(<App />);

  fireEvent.change(await screen.findByPlaceholderText("Username"), {
    target: { value: "tony" },
  });
  fireEvent.change(screen.getByPlaceholderText("Password"), {
    target: { value: "strong-password" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

  await waitFor(() =>
    expect(screen.getByText(/tony/)).toBeInTheDocument(),
  );
  expect(localStorage.getItem("copilot_auth_token")).toBe("test-token");
});

test("hides administration from viewers", async () => {
  api.getAuthStatus.mockResolvedValue({ enabled: true });
  api.getAuthMe.mockResolvedValue({
    authenticated: true,
    username: "reader",
    role: "viewer",
  });

  render(<App />);

  expect(await screen.findByText(/reader/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Administration" })).not.toBeInTheDocument();
});
