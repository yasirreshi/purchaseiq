// Clicking the toolbar icon opens the side panel. The click also gives the extension access to
// that one tab (activeTab), so it can read a product page on any store without asking for every site.
import { checkTracked, startTimer } from './track.js';

chrome.action.onClicked.addListener((tab) => {
  chrome.sidePanel.open({ windowId: tab.windowId });
  chrome.action.setBadgeText({ text: '' });
});

// Price tracking
startTimer();
chrome.alarms.onAlarm.addListener(({ name }) => name === 'prices' && checkTracked());
chrome.notifications.onClicked.addListener((url) => {
  chrome.tabs.create({ url });
  chrome.notifications.clear(url);
});
