"use client";

import { useEffect, useRef, useState } from "react";

const KAKAO_KEY = process.env.NEXT_PUBLIC_KAKAO_JS_KEY;
const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

type MapCandidate = {
  address: string;
  lat: number;
  lng: number;
  zone_type: string;
  soft_score: number | null;
  final_rank: number | null;
  geocode_source?: string | null;
};

// Kakao Maps SDK는 공식 npm 타입 패키지가 없어 window 전역에 최소한의 타입만 선언한다.
type KakaoMaps = {
  load: (cb: () => void) => void;
  LatLng: new (lat: number, lng: number) => unknown;
  LatLngBounds: new () => { extend: (pos: unknown) => void };
  Map: new (container: HTMLElement, opts: { center: unknown; level: number }) => {
    setBounds: (bounds: unknown) => void;
  };
  Marker: new (opts: { position: unknown; map: unknown; image: unknown }) => unknown;
  MarkerImage: new (src: string, size: unknown) => unknown;
  Size: new (w: number, h: number) => unknown;
  InfoWindow: new (opts: { content: string }) => { open: (map: unknown, marker: unknown) => void; close: () => void };
  event: { addListener: (target: unknown, type: string, handler: () => void) => void };
};

declare global {
  interface Window {
    kakao?: { maps: KakaoMaps };
  }
}

const RANK_COLOR: Record<number, string> = {
  1: "#f59e0b",
  2: "#a1a1aa",
  3: "#ea580c",
};

export function CandidateMap({ runId }: { runId: string }) {
  const mapRef = useRef<HTMLDivElement>(null);
  const [sdkLoaded, setSdkLoaded] = useState(false);
  const [sdkFailed, setSdkFailed] = useState(!KAKAO_KEY);
  const [candidates, setCandidates] = useState<MapCandidate[]>([]);

  useEffect(() => {
    fetch(`${API_URL}/analyze/${runId}/candidates`)
      .then((r) => r.json())
      .then((data) => setCandidates(data.candidates || []))
      .catch(() => setCandidates([]));
  }, [runId]);

  useEffect(() => {
    if (!KAKAO_KEY) {
      return;
    }
    if (window.kakao?.maps) {
      queueMicrotask(() => setSdkLoaded(true));
      return;
    }
    const script = document.createElement("script");
    script.src = `https://dapi.kakao.com/v2/maps/sdk.js?appkey=${KAKAO_KEY}&autoload=false`;
    script.onload = () => window.kakao!.maps.load(() => setSdkLoaded(true));
    script.onerror = () => setSdkFailed(true);
    document.head.appendChild(script);
  }, []);

  useEffect(() => {
    if (!sdkLoaded || !mapRef.current || candidates.length === 0 || !window.kakao) return;

    const { kakao } = window;
    const center = new kakao.maps.LatLng(candidates[0].lat, candidates[0].lng);
    const map = new kakao.maps.Map(mapRef.current, { center, level: 6 });
    const bounds = new kakao.maps.LatLngBounds();

    candidates.forEach((c) => {
      const position = new kakao.maps.LatLng(c.lat, c.lng);
      bounds.extend(position);

      const color = c.final_rank
        ? RANK_COLOR[c.final_rank] ?? "#6366f1"
        : c.soft_score != null
          ? "#6366f1"
          : "#a1a1aa";
      const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="26" height="26"><circle cx="13" cy="13" r="9" fill="${color}" stroke="white" stroke-width="2"/></svg>`;

      const marker = new kakao.maps.Marker({
        position,
        map,
        image: new kakao.maps.MarkerImage(
          `data:image/svg+xml;charset=UTF-8,${encodeURIComponent(svg)}`,
          new kakao.maps.Size(26, 26)
        ),
      });

      const approxLabel = c.geocode_source === "district_center" ? " · 구 중심 근사" : "";
      const label = c.final_rank ? `${c.address} (${c.final_rank}위${approxLabel})` : `${c.address}${approxLabel}`;
      const infowindow = new kakao.maps.InfoWindow({
        content: `<div style="padding:6px 10px;font-size:12px;white-space:nowrap;">${label}</div>`,
      });
      kakao.maps.event.addListener(marker, "mouseover", () => infowindow.open(map, marker));
      kakao.maps.event.addListener(marker, "mouseout", () => infowindow.close());
    });

    map.setBounds(bounds);
  }, [sdkLoaded, candidates]);

  if (sdkFailed) {
    return (
      <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-6 text-sm text-[var(--muted)]">
        지도를 표시하려면 Kakao Map JS 키가 필요합니다.{" "}
        <code className="text-xs">NEXT_PUBLIC_KAKAO_JS_KEY</code> 환경변수를 설정해주세요.
      </div>
    );
  }

  return (
    <div className="overflow-hidden rounded-2xl border border-[var(--border)]">
      <div ref={mapRef} className="h-80 w-full bg-[var(--surface)]" />
      <div className="flex flex-wrap gap-3 border-t border-[var(--border)] bg-[var(--surface)] px-4 py-2 text-xs text-[var(--muted)]">
        <span className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-amber-500" />1~3위
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-indigo-500" />통과 후보
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-zinc-400" />제외 후보
        </span>
        {candidates.some((c) => c.geocode_source === "district_center") && (
          <span>일부 좌표는 주소 변환 실패로 구 중심을 사용했습니다.</span>
        )}
      </div>
    </div>
  );
}
