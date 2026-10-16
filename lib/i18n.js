// UI strings (Hebrew/English) and locale default.
//
// Hebrew is the default for everyone; a manual switch to English is remembered
// (localStorage) and wins on later visits.

const STORE_KEY = 'campus-nav-lang2';

export const STRINGS = {
  he: {
    searchPlaceholder: 'חיפוש חדר או בניין',
    searchAria: 'חיפוש יעד',
    langGroupAria: 'בחירת שפה',
    clearAria: 'נקה בחירה',
    locateAria: 'מרכז למיקום שלי',
    dataLoadFail: 'לא ניתן לטעון את נתוני הקמפוס',
    noRoute: 'אין מסלול הליכה למיקום הזה',
    offRoute: 'מחוץ למסלול, מחשב מחדש',
    gpsError: (msg) => `שגיאת GPS: ${msg}`,
    tapToLocate: 'לחץ על המפה לקביעת המיקום שלך, או על כפתור המיקום',
    gpsToLocate: 'לחץ על כפתור המיקום כדי לאתר אותך ב-GPS',
    clickModeNote: 'מצב בדיקה (/click): לחיצה על המפה קובעת את מיקומך',
    unverified: 'מיקום לא מאומת',
    routesToBuilding: 'ניווט לבניין',
    buildingLabel: 'בניין',
    pickTarget: 'בחר יעד מהחיפוש',
    routeSummary: (m, min) => ` · ${m} מ׳ (בערך ${min} דק׳)`,
    recalc: 'חשב מחדש',
    location: (lat, lng) => `מיקום: ${lat}, ${lng}`,
    accuracy: (acc) => ` · דיוק ±${acc} מ׳`,
    manualPos: ' (נקבע בלחיצה)',
    gmapsLink: 'פתח בניווט של Google Maps',
    ambiguousWarn: 'שים לב: מיקום היעד מוערך, ייתכן שאינו מדויק',
    farWarn: (flag) => `שים לב: היעד רחוק מהשביל הקרוב (${flag})`,
  },
  en: {
    searchPlaceholder: 'Search room or building',
    searchAria: 'Search destination',
    langGroupAria: 'Choose language',
    clearAria: 'Clear selection',
    locateAria: 'Center on my location',
    dataLoadFail: "Couldn't load campus data",
    noRoute: 'No walking route to this place',
    offRoute: 'Off route, recalculating',
    gpsError: (msg) => `GPS error: ${msg}`,
    tapToLocate: 'Tap the map to set your location, or tap the location button',
    gpsToLocate: 'Tap the location button to find you by GPS',
    clickModeNote: 'Test mode (/click): tapping the map sets your location',
    unverified: 'Unverified location',
    routesToBuilding: 'routes to building',
    buildingLabel: 'Building',
    pickTarget: 'Pick a destination from search',
    routeSummary: (m, min) => ` · ${m} m (about ${min} min)`,
    recalc: 'Recalculate',
    location: (lat, lng) => `Location: ${lat}, ${lng}`,
    accuracy: (acc) => ` · accuracy ±${acc} m`,
    manualPos: ' (set by tap)',
    gmapsLink: 'Open in Google Maps navigation',
    ambiguousWarn: 'Note: this destination location is approximate and may be inaccurate',
    farWarn: (flag) => `Note: destination is far from the nearest path (${flag})`,
  },
};

export function initialLocale() {
  try {
    const saved = localStorage.getItem(STORE_KEY);
    if (saved === 'he' || saved === 'en') return saved;
  } catch {
    // storage unavailable (private mode etc.): fall through to Hebrew
  }
  return 'he';
}

export function saveLocale(locale) {
  try {
    localStorage.setItem(STORE_KEY, locale);
  } catch {
    // storage unavailable: the choice just won't persist
  }
}
