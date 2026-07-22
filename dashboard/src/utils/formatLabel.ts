/**
 * formatLabel.ts
 * Converts raw snake_case/internal identifiers into clean, human-readable
 * display strings for the SAGAR-AI dashboard.
 */

/** Explicit lookup table — highest priority */
const LABEL_MAP: Record<string, string> = {
  // Commodities
  lpg:                   'LPG',
  lng:                   'LNG',
  crude_oil:             'Crude Oil',
  textiles_apparel:      'Textiles & Apparel',
  pharmaceuticals:       'Pharmaceuticals',
  fertilizers:           'Fertilizers',
  electronics:           'Electronics',

  // Ports
  deendayal_kandla:      'Deendayal Port (Kandla)',
  jnpa_nhava_sheva:      'JNPA (Nhava Sheva)',
  sikka_jamnagar:        'Sikka (Jamnagar)',
  new_mangalore:         'New Mangalore Port',
  mundra:                'Mundra Port',
  chennai:               'Chennai Port',
  vishakhapatnam:        'Visakhapatnam Port',
  paradip:               'Paradip Port',
  haldia:                'Haldia Port',

  // Corridors / rules
  hormuz_default_mod:    'Hormuz Standard Reroute',
  red_sea_high:          'Red Sea High-Risk Reroute',
  malacca_mod:           'Malacca Moderate Reroute',
  bab_el_mandeb_high:    'Bab-el-Mandeb High-Risk Reroute',

  // Misc risk tiers
  high:                  'High',
  moderate:              'Moderate',
  low:                   'Low',
};

/**
 * Formats a raw key into a clean display string.
 * Falls back to Title Case conversion if no explicit mapping exists.
 */
export function formatLabel(raw: string): string {
  if (!raw) return '';
  const key = raw.trim().toLowerCase().replace(/[-\s]+/g, '_');
  if (LABEL_MAP[key]) return LABEL_MAP[key];
  // Generic fallback: split on underscore/hyphen, Title Case each word
  return raw
    .replace(/[_-]/g, ' ')
    .replace(/\b\w/g, c => c.toUpperCase());
}

/**
 * Formats an array of raw labels into a comma-separated, human-readable string.
 */
export function formatLabelList(items: string[]): string {
  return items.map(formatLabel).join(', ');
}
