import type { ReactNode } from 'react';

const icon = (d: ReactNode, size = 20) =>
  function Icon({ className }: { className?: string }) {
    return (
      <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="1.8"
        strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className={className}>
        {d}
      </svg>
    );
  };

export const LayersIcon = icon(<><path d="m12 3 9 5-9 5-9-5 9-5Z" /><path d="m3 13 9 5 9-5" /></>);
export const SparkIcon = icon(<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6" />);
export const PulseIcon = icon(<path d="M3 12h4l3-8 4 16 3-8h4" />);
export const GearIcon = icon(<><path d="M4 7h9M17 7h3M4 17h3M11 17h9" /><circle cx="15" cy="7" r="2" /><circle cx="9" cy="17" r="2" /></>);
export const ChartIcon = icon(<path d="M6 20v-4M12 20V5M18 20v-9" />);
export const ListIcon = icon(<path d="M9 6h11M9 12h11M9 18h11M4 6h.01M4 12h.01M4 18h.01" />);
export const BoardIcon = icon(<><rect x="3" y="4" width="5" height="16" rx="1.5" /><rect x="10" y="4" width="5" height="10" rx="1.5" /><rect x="17" y="4" width="4" height="13" rx="1.5" /></>);
export const DiffIcon = icon(<><path d="M7 3v12M3 7h8M14 17h7" /><circle cx="17.5" cy="7.5" r="3.5" /></>);
export const SearchIcon = icon(<><circle cx="11" cy="11" r="7" /><path d="m20 20-4-4" /></>, 18);
export const CloseIcon = icon(<path d="M6 6l12 12M18 6 6 18" />);
export const RefreshIcon = icon(<><path d="M20 11a8 8 0 0 0-14.5-4.5L4 8" /><path d="M4 4v4h4M4 13a8 8 0 0 0 14.5 4.5L20 16" /><path d="M20 20v-4h-4" /></>, 18);
export const ExternalIcon = icon(<><path d="M14 4h6v6M20 4l-9 9" /><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" /></>, 16);
export const ChevronLeft = icon(<path d="m15 6-6 6 6 6" />);
export const ChevronRight = icon(<path d="m9 6 6 6-6 6" />);
export const ChevronDown = icon(<path d="m6 9 6 6 6-6" />, 18);
export const ArrowRight = icon(<path d="M5 12h14M13 6l6 6-6 6" />, 16);
export const TrashIcon = icon(<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3" />, 18);
export const KeyIcon = icon(<><circle cx="8" cy="15" r="4" /><path d="m11 12 9-9M17 6l3 3" /></>, 18);
export const PlusIcon = icon(<path d="M12 5v14M5 12h14" />, 18);
export const StarIcon = icon(<path d="m12 3.5 2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8-4.3-4.1 5.9-.9L12 3.5Z" />, 18);
export const CopyIcon = icon(<><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M5 15V5a1 1 0 0 1 1-1h10" /></>, 16);
export const PencilIcon = icon(<path d="M4 20h4L19 9l-4-4L4 16v4ZM13 7l4 4" />, 16);
