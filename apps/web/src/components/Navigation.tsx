"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const pages = [["/desk", "Desk"], ["/portfolio", "Portfolio"], ["/shield", "Shield"], ["/proof", "Proof"]];

export function Navigation() {
  const path = usePathname();

  return (
    <nav className="site-nav" aria-label="Main">
      {pages.map(([href, label]) => {
        const active = path === href || (href === "/desk" && path.startsWith("/company/"));
        return <Link key={href} href={href} aria-current={active ? "page" : undefined}>{label}</Link>;
      })}
    </nav>
  );
}
