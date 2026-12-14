"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { adminRequest } from "@/lib/studio/api";

export default function LoginPage() {
  const router = useRouter();
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    try {
      await adminRequest("/api/v1/admin/session", null, {
        method: "POST",
        body: JSON.stringify({ username, password }),
      });
      router.replace("/studio");
    } catch (caught) {
      const code = caught instanceof Error ? caught.message : "login_failed";
      setError(code === "login_locked" ? "로그인 시도가 잠시 제한되었습니다." : "로그인하지 못했습니다.");
    }
  }

  return (
    <main lang="ko" className="mx-auto flex min-h-dvh max-w-sm flex-col justify-center px-4">
      <p className="font-semibold tracking-tight">yeseung. Studio</p>
      <h1 className="mt-2 text-2xl font-semibold tracking-tight">관리자 로그인</h1>
      <form onSubmit={(event) => void submit(event)} className="mt-8 space-y-4">
        <label className="block text-sm">
          아이디
          <input
            value={username}
            onChange={(event) => setUsername(event.target.value)}
            autoComplete="username"
            className="field mt-1 w-full"
          />
        </label>
        <label className="block text-sm">
          비밀번호
          <input
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            autoComplete="current-password"
            className="field mt-1 w-full"
          />
        </label>
        {error ? <p className="text-sm text-danger">{error}</p> : null}
        <button type="submit" className="btn btn-primary w-full">
          로그인
        </button>
      </form>
    </main>
  );
}
