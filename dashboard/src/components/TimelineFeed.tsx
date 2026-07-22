import type { GDELTAlert } from '../types';
import { SignalIntelFeed } from './SignalIntelFeed';

interface TimelineFeedProps {
  alerts: GDELTAlert[];
  isManualMode: boolean;
}

export default function TimelineFeed({ alerts, isManualMode }: TimelineFeedProps) {
  return <SignalIntelFeed alerts={alerts} isManualMode={isManualMode} />;
}
