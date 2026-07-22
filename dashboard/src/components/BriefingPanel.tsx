import React from 'react';
import { BriefingTimeline } from './BriefingTimeline';

interface BriefingPanelProps {
  briefing: {
    text: string;
    is_cached_fallback: boolean;
  } | null;
  loading: boolean;
}

export const BriefingPanel: React.FC<BriefingPanelProps> = ({ briefing, loading }) => {
  return <BriefingTimeline briefing={briefing} loading={loading} />;
};
