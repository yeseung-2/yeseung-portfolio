import type { Metadata } from "next";
import { InquiryLookup } from "@/components/inquiry/InquiryLookup";
import { containerClass } from "@/components/layout/container";

export const metadata: Metadata = {
  title: "문의 조회",
  robots: { index: false },
};

export default function InquiryPage() {
  return (
    <main className={`${containerClass} grid grid-cols-1 gap-12 pb-28 pt-14 md:pb-40 md:pt-28 lg:grid-cols-12 lg:gap-x-8`}>
      <div className="lg:col-span-5">
        <h1 className="type-title">문의 조회</h1>
        <p className="mt-6 max-w-md text-muted">접수할 때 받은 문의 번호와 조회 토큰을 입력해 주세요.</p>
      </div>
      <div className="lg:col-span-6 lg:col-start-7">
        <InquiryLookup />
      </div>
    </main>
  );
}
