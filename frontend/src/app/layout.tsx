import type { Metadata } from "next";
import "./globals.css";
import RuntimeStatus from "@/components/RuntimeStatus";

export const metadata: Metadata = {
  title: "업무자료 자동 집계",
  description: "조사 엑셀을 올려 시트를 인식하고 조건별로 집계합니다",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="ko">
      <body className="antialiased">
        {children}
        <RuntimeStatus />
      </body>
    </html>
  );
}
