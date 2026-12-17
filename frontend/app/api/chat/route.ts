import { NextRequest, NextResponse } from "next/server";

export async function POST(request: NextRequest) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 60000);
  try {
    const body = await request.json();
    const response = await fetch(`${process.env.BACKEND_INTERNAL_URL ?? "http://localhost:8000"}/api/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      cache: "no-store",
      signal: controller.signal,
    });
    return NextResponse.json(await response.json(), { status: response.status });
  } catch {
    return NextResponse.json({ detail: "L'assistant est temporairement indisponible." }, { status: 503 });
  } finally {
    clearTimeout(timer);
  }
}
