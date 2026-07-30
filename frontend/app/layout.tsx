import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "MFC 입지 최적화 에이전트",
  description: "서울 내 MFC(Micro Fulfillment Center) 최적 입지를 분석하는 AI 에이전트",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="ko" className="h-full antialiased">
      <body className="min-h-full flex flex-col">{children}</body>
    </html>
  );
}
