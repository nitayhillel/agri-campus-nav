// UI strings (Hebrew/English) and locale detection.
//
// Default-language convention (the standard approach websites use):
//   1. an explicit choice the user made before (localStorage), else
//   2. the device/browser language via navigator.language, else
//   3. English.

export const STRINGS = {
  he: {
    searchPlaceholder: 'חיפוש חדר או בניין',
    searchAria: 'חיפוש יעד',
    langGroupAria: 'בחירת שפה',
    gpsStart: 'הפעל GPS',
    gpsStop: 'עצור GPS',
    clearAria: 'נקה בחירה',
    dataLoadFail: 'לא ניתן לטעון את נתוני הקמפוס',
    noRoute: 'אין מסלול הליכה למיקום הזה',
    offRoute: 'מחוץ למסלול, מחשב מחדש',
    gpsError: (msg) => `שגיאת GPS: ${msg}`,
    tapToLocate: 'לחץ על המפה לקביעת המיקום שלך, או הפעל GPS',
    unverified: 'מיקום לא מאומת',
    routesToBuilding: 'ניווט לבניין',
    buildingLabel: 'בניין',
    pickTarget: 'בחר יעד מהחיפוש',
    routeSummary: (m, min) => ` · ${m} מ׳ (בערך ${min} דק׳)`,
    recalc: 'חשב מחדש',
    location: (lat, lng) => `מיקום: ${lat}, ${lng}`,
    accuracy: (acc) => ` · דיוק ±${acc} מ׳`,
    manualPos: ' (נקבע ידנית)',
    gmapsLink: 'פתח בניווט של Google Maps',
    ambiguousWarn: 'שים לב: מיקום היעד מוערך, ייתכן שאינו מדויק',
    farWarn: (flag) => `שים לב: היעד רחוק מהשביל הקרוב (${flag})`,
  },
  en: {
    searchPlaceholder: 'Search room or building',
    searchAria: 'Search destination',
    langGroupAria: 'Choose language',
    gpsStart: 'Start GPS',
    gpsStop: 'Stop GPS',
    clearAria: 'Clear selection',
    dataLoadFail: "Couldn't load campus data",
    noRoute: 'No walking route to this place',
    offRoute: 'Off route, recalculating',
    gpsError: (msg) => `GPS error: ${msg}`,
    tapToLocate: 'Tap the map to set your location, or start GPS',
    unverified: 'Unverified location',
    routesToBuilding: 'routes to building',
    buildingLabel: 'Building',
    pickTarget: 'Pick a destination from search',
    routeSummary: (m, min) => ` · ${m} m (about ${min} min)`,
    recalc: 'Recalculate',
    location: (lat, lng) => `Location: ${lat}, ${lng}`,
    accuracy: (acc) => ` · accuracy ±${acc} m`,
    manualPos: ' (set manually)',
    gmapsLink: 'Open in Google Maps navigation',
    ambiguousWarn: 'Note: this destination location is approximate and may be inaccurate',
    farWarn: (flag) => `Note: destination is far from the nearest path (${flag})`,
  },
};

export function detectLocale() {
  try {
    const saved = localStorage.getItem('campus-nav-lang');
    if (saved === 'he' || saved === 'en') return saved;
  } catch {
    // storage unavailable (private mode etc.): fall through to the browser language
  }
  try {
    const nav = (navigator.language || navigator.userLanguage || 'en').toLowerCase();
    if (nav.startsWith('he')) return 'he';
  } catch {
    // very old browser: fall through to English
  }
  return 'en';
}

export function saveLocale(locale) {
  try {
    localStorage.setItem('campus-nav-lang', locale);
  } catch {
    // storage unavailable: the choice just won't persist
  }
}
