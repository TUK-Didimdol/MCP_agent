"use client";

import { useEffect, useRef, useState } from "react";

const KAKAO_KEY = process.env.NEXT_PUBLIC_KAKAO_JS_KEY;
const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8002";

export type MapCandidate = {
  address: string;
  district?: string | null;
  lat: number | null;
  lng: number | null;
  zone_type: string;
  pop_density: number | null;
  worker_ratio: number | null;
  floor_area: number | null;
  floors: number | null;
  basement_floors: number | null;
  soft_score: number | null;
  final_rank: number | null;
  geocode_source?: string | null;
  population_match_level?: string | null;
  rent_market?: string | null;
  rent_rate_thousand_sqm?: number | null;
  rent_period?: string | null;
  rent_match_level?: string | null;
  rent_distance_m?: number | null;
  estimated_monthly_rent_won?: number | null;
  rent_estimate_note?: string | null;
};

export type MapFocusTarget = Pick<MapCandidate, "address">;

type ResolvedMapCandidate = MapCandidate & {
  lat: number;
  lng: number;
};

type KakaoMap = {
  setBounds: (bounds: unknown) => void;
  setCenter: (position: unknown) => void;
};

type KakaoAddressResult = {
  x: string;
  y: string;
};

type KakaoKeywordResult = {
  x: string;
  y: string;
  place_name: string;
};

type KakaoGeocoder = {
  addressSearch: (
    address: string,
    callback: (results: KakaoAddressResult[], status: string) => void
  ) => void;
};

type KakaoPlaces = {
  keywordSearch: (
    keyword: string,
    callback: (results: KakaoKeywordResult[], status: string) => void
  ) => void;
};

// Kakao Maps SDK는 공식 npm 타입 패키지가 없어 window 전역에 최소한의 타입만 선언한다.
type KakaoMaps = {
  load: (cb: () => void) => void;
  LatLng: new (lat: number, lng: number) => unknown;
  LatLngBounds: new () => { extend: (pos: unknown) => void };
  Map: new (container: HTMLElement, opts: { center: unknown; level: number }) => KakaoMap;
  Marker: new (opts: { position: unknown; map: unknown; image: unknown; zIndex?: number }) => unknown;
  MarkerImage: new (src: string, size: unknown) => unknown;
  Size: new (w: number, h: number) => unknown;
  InfoWindow: new (opts: { content: string }) => { open: (map: unknown, marker: unknown) => void; close: () => void };
  event: { addListener: (target: unknown, type: string, handler: () => void) => void };
  services: {
    Geocoder: new () => KakaoGeocoder;
    Places: new () => KakaoPlaces;
    Status: { OK: string };
  };
};

declare global {
  interface Window {
    kakao?: { maps: KakaoMaps };
  }
}

const RANK_GRADIENT: Record<number, { start: string; end: string }> = {
  1: { start: "#fcd34d", end: "#f59e0b" },
  2: { start: "#d4d4d8", end: "#a1a1aa" },
  3: { start: "#fb923c", end: "#ea580c" },
};

type MapCenter = { lat: number; lng: number };

const SEOUL_DEFAULT_CENTER = { lat: 37.5665, lng: 126.978 };
const KAKAO_SDK_SCRIPT_ID = "kakao-maps-sdk";

let kakaoSdkPromise: Promise<KakaoMaps> | null = null;

function loadKakaoSdk(key: string) {
  if (window.kakao?.maps.services) {
    return Promise.resolve(window.kakao.maps);
  }
  if (kakaoSdkPromise) return kakaoSdkPromise;

  kakaoSdkPromise = new Promise<KakaoMaps>((resolve, reject) => {
    const existingScript = document.getElementById(
      KAKAO_SDK_SCRIPT_ID
    ) as HTMLScriptElement | null;
    const script = existingScript ?? document.createElement("script");

    const handleLoad = () => {
      if (!window.kakao) {
        reject(new Error("Kakao Maps SDK 전역 객체를 찾을 수 없습니다."));
        return;
      }

      window.kakao.maps.load(() => {
        if (window.kakao?.maps.services) {
          resolve(window.kakao.maps);
        } else {
          reject(new Error("Kakao Maps services 라이브러리를 불러오지 못했습니다."));
        }
      });
    };

    script.addEventListener("load", handleLoad, { once: true });
    script.addEventListener(
      "error",
      () => reject(new Error("Kakao Maps SDK 스크립트를 불러오지 못했습니다.")),
      { once: true }
    );

    if (!existingScript) {
      script.id = KAKAO_SDK_SCRIPT_ID;
      script.async = true;
      script.src = `https://dapi.kakao.com/v2/maps/sdk.js?appkey=${key}&autoload=false&libraries=services,clusterer`;
      document.head.appendChild(script);
    }
  });

  return kakaoSdkPromise;
}

type CandidateMapProps = {
  runId: string;
  focusTarget: MapFocusTarget | null;
  onCandidateClick: (candidate: MapCandidate) => void;
};

function candidateDisplayPriority(candidate: MapCandidate) {
  if (candidate.final_rank === 1) return 50;
  if (candidate.final_rank === 2) return 40;
  if (candidate.final_rank === 3) return 30;
  if (candidate.soft_score != null) return 20;
  return 10;
}

function escapeHtml(value: string) {
  return value.replace(
    /[&<>'"]/g,
    (character) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" })[
        character
      ]!
  );
}

export function CandidateMap({ runId, focusTarget, onCandidateClick }: CandidateMapProps) {
  const mapRef = useRef<HTMLDivElement>(null);
  const mapInstanceRef = useRef<KakaoMap | null>(null);
  const [sdkLoaded, setSdkLoaded] = useState(false);
  const [sdkFailed, setSdkFailed] = useState(!KAKAO_KEY);
  const [candidates, setCandidates] = useState<MapCandidate[]>([]);
  const [mappedCandidates, setMappedCandidates] = useState<ResolvedMapCandidate[]>([]);
  const [mapCenter, setMapCenter] = useState<MapCenter>(SEOUL_DEFAULT_CENTER);
  const [coordinatesReady, setCoordinatesReady] = useState(false);
  const [unresolvedCount, setUnresolvedCount] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    fetch(`${API_URL}/analyze/${runId}/candidates`, { signal: controller.signal })
      .then((r) => r.json())
      .then((data) => {
        setCandidates(data.candidates || []);
        if (
          Number.isFinite(data.map_center?.lat) &&
          Number.isFinite(data.map_center?.lng)
        ) {
          setMapCenter(data.map_center);
        } else {
          setMapCenter(SEOUL_DEFAULT_CENTER);
        }
        setMappedCandidates([]);
        setCoordinatesReady(false);
        setUnresolvedCount(0);
      })
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") return;
        setCandidates([]);
        setMappedCandidates([]);
        setCoordinatesReady(true);
      });

    return () => controller.abort();
  }, [runId]);

  useEffect(() => {
    if (!KAKAO_KEY) {
      return;
    }

    let cancelled = false;
    void loadKakaoSdk(KAKAO_KEY)
      .then(() => {
        if (!cancelled) setSdkLoaded(true);
      })
      .catch(() => {
        if (!cancelled) setSdkFailed(true);
      });

    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!sdkLoaded || !window.kakao) return;

    let cancelled = false;
    if (candidates.length === 0) return;

    const { maps } = window.kakao;
    const geocoder = new maps.services.Geocoder();
    const places = new maps.services.Places();

    const searchByAddress = (address: string): Promise<MapCenter | null> =>
      new Promise((resolve) => {
        geocoder.addressSearch(address, (results, status) => {
          const result = status === maps.services.Status.OK ? results[0] : null;
          const lat = result ? Number(result.y) : NaN;
          const lng = result ? Number(result.x) : NaN;
          resolve(Number.isFinite(lat) && Number.isFinite(lng) ? { lat, lng } : null);
        });
      });

    const searchByKeyword = (address: string): Promise<MapCenter | null> =>
      new Promise((resolve) => {
        places.keywordSearch(address, (results, status) => {
          const result = status === maps.services.Status.OK ? results[0] : null;
          const lat = result ? Number(result.y) : NaN;
          const lng = result ? Number(result.x) : NaN;
          resolve(Number.isFinite(lat) && Number.isFinite(lng) ? { lat, lng } : null);
        });
      });

    const searchAddressOnce = async (address: string): Promise<MapCenter | null> => {
      // 1차: addressSearch (정확한 주소 검색)
      const byAddress = await searchByAddress(address);
      if (byAddress) return byAddress;

      // 2차: keywordSearch (키워드 기반 장소 검색 — 지번 주소도 처리 가능)
      const byKeyword = await searchByKeyword(address);
      if (byKeyword) return byKeyword;

      return null;
    };

    const searchAddress = async (address: string) => {
      for (let attempt = 0; attempt < 3; attempt += 1) {
        const coordinates = await searchAddressOnce(address);
        if (coordinates) return coordinates;
        if (attempt < 2) {
          await new Promise((resolve) => window.setTimeout(resolve, 200));
        }
      }
      return null;
    };

    const resolveCandidate = async (
      candidate: MapCandidate
    ): Promise<ResolvedMapCandidate | null> => {
      if (
        candidate.geocode_source !== "district_center" &&
        candidate.geocode_source !== "unresolved" &&
        candidate.lat != null &&
        candidate.lng != null &&
        Number.isFinite(candidate.lat) &&
        Number.isFinite(candidate.lng)
      ) {
        return candidate as ResolvedMapCandidate;
      }

      // 건축물대장의 대지위치를 그대로 Kakao 주소 검색에 전달한다.
      const coordinates = await searchAddress(candidate.address);
      return coordinates
        ? ({ ...candidate, ...coordinates, geocode_source: "kakao_js_address" } as ResolvedMapCandidate)
        : null;
    };

    const resolveCandidates = async () => {
      const resolved: Array<ResolvedMapCandidate | null> = [];

      // 호출이 몰려 정상 주소가 누락되지 않도록 후보 주소를 한 개씩 처리한다.
      for (const candidate of candidates) {
        if (cancelled) return;
        try {
          resolved.push(await resolveCandidate(candidate));
        } catch {
          resolved.push(null);
        }
      }
      if (cancelled) return;

      const validCandidates = resolved.filter(
        (candidate): candidate is ResolvedMapCandidate => candidate !== null
      );
      setMappedCandidates(validCandidates);
      setUnresolvedCount(candidates.length - validCandidates.length);
      setCoordinatesReady(true);
    };

    void resolveCandidates();

    return () => {
      cancelled = true;
    };
  }, [sdkLoaded, candidates]);

  useEffect(() => {
    if (!sdkLoaded || !mapRef.current || !window.kakao) {
      return;
    }

    const { kakao } = window;
    const firstCandidate = mappedCandidates[0];
    const center = new kakao.maps.LatLng(
      firstCandidate?.lat ?? mapCenter.lat,
      firstCandidate?.lng ?? mapCenter.lng
    );
    const map = new kakao.maps.Map(mapRef.current, {
      center,
      level: firstCandidate ? 6 : 8,
    });
    const bounds = new kakao.maps.LatLngBounds();

    // 낮은 우선순위부터 그려 TOP3 마커가 항상 일반 후보 위에 보이도록 한다.
    [...mappedCandidates]
      .sort(
        (a, b) =>
          candidateDisplayPriority(a) - candidateDisplayPriority(b)
      )
      .forEach((c) => {
      const position = new kakao.maps.LatLng(c.lat, c.lng);
      bounds.extend(position);

      const rankGradient = c.final_rank ? RANK_GRADIENT[c.final_rank] : null;
      const solidColor = c.soft_score != null ? "#6366f1" : "#515151";
      const gradientDefinition = rankGradient
        ? `<defs><linearGradient id="rank-marker" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="${rankGradient.start}"/><stop offset="100%" stop-color="${rankGradient.end}"/></linearGradient></defs>`
        : "";
      const markerFill = rankGradient ? "url(#rank-marker)" : solidColor;
      const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="26" height="26">${gradientDefinition}<circle cx="13" cy="13" r="9" fill="${markerFill}" stroke="white" stroke-width="2"/></svg>`;

      const marker = new kakao.maps.Marker({
        position,
        map,
        image: new kakao.maps.MarkerImage(
          `data:image/svg+xml;charset=UTF-8,${encodeURIComponent(svg)}`,
          new kakao.maps.Size(26, 26)
        ),
        zIndex: candidateDisplayPriority(c),
      });

      const label = c.final_rank
        ? `${c.address} (${c.final_rank}위)`
        : c.address;
      const infowindow = new kakao.maps.InfoWindow({
        content: `<div style="padding:6px 10px;background:#fff;color:#111827;font-size:12px;font-weight:600;white-space:nowrap;">${escapeHtml(label)}</div>`,
      });
      kakao.maps.event.addListener(marker, "mouseover", () => infowindow.open(map, marker));
      kakao.maps.event.addListener(marker, "mouseout", () => infowindow.close());
      kakao.maps.event.addListener(marker, "click", () => onCandidateClick(c));
    });

    if (mappedCandidates.length > 0) {
      map.setBounds(bounds);
    }
    mapInstanceRef.current = map;
  }, [sdkLoaded, coordinatesReady, mapCenter, mappedCandidates, onCandidateClick]);

  useEffect(() => {
    if (!focusTarget || !sdkLoaded || !window.kakao || !mapInstanceRef.current) return;

    const mappedTarget = mappedCandidates.find(
      (candidate) => candidate.address === focusTarget.address
    );
    if (!mappedTarget) return;

    const position = new window.kakao.maps.LatLng(mappedTarget.lat, mappedTarget.lng);
    mapInstanceRef.current.setCenter(position);
  }, [focusTarget, sdkLoaded, mappedCandidates]);

  if (sdkFailed) {
    return (
      <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-6 text-sm text-[var(--muted)]">
        지도를 표시하려면 Kakao Map JS 키가 필요합니다.{" "}
        <code className="text-xs">NEXT_PUBLIC_KAKAO_JS_KEY</code> 환경변수를 설정해주세요.
      </div>
    );
  }

  return (
    <div id="candidate-map" className="overflow-hidden rounded-2xl border border-[var(--border)]">
      <div className="relative">
        <div ref={mapRef} className="h-80 w-full bg-[var(--surface)]" />
        {!coordinatesReady && candidates.length > 0 && (
          <div className="pointer-events-none absolute right-3 top-3 rounded-lg border border-[var(--border)] bg-[var(--surface)]/90 px-3 py-2 text-xs text-[var(--muted)] shadow-sm">
            후보 주소 위치를 검색하고 있습니다.
          </div>
        )}
        {coordinatesReady && candidates.length > 0 && mappedCandidates.length === 0 && (
          <div className="pointer-events-none absolute right-3 top-3 max-w-xs rounded-lg border border-[var(--border)] bg-[var(--surface)]/90 px-3 py-2 text-xs text-[var(--muted)] shadow-sm">
            정확히 확인된 후보 위치가 없어 기본 지도를 표시합니다.
          </div>
        )}
      </div>
      <div className="flex flex-wrap gap-3 border-t border-[var(--border)] bg-[var(--surface)] px-4 py-2 text-xs text-[var(--muted)]">
        <span className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-gradient-to-br from-amber-300 to-amber-500" />
          1위
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-gradient-to-br from-zinc-300 to-zinc-400" />
          2위
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-gradient-to-br from-orange-400 to-orange-600" />
          3위
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-indigo-500" />통과 후보
        </span>
        <span className="flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-[#515151]" />제외 후보
        </span>
        {unresolvedCount > 0 && (
          <span>{unresolvedCount}개 후보는 정확한 주소 좌표를 찾지 못해 지도에서 제외했습니다.</span>
        )}
      </div>
    </div>
  );
}
