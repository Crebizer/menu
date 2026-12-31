const PROPS = PropertiesService.getScriptProperties();
const TG_TOKEN = (PROPS.getProperty('TG_BOT_TOKEN') || '').trim();
const ALLOWED_CHAT_ID = (PROPS.getProperty('TG_CHAT_ID') || '').trim();
const GEMINI_KEY = (PROPS.getProperty('GEMINI_API_KEY') || '').trim();
const GH_TOKEN = (PROPS.getProperty('GH_TOKEN') || '').trim();
const GH_REPO = (PROPS.getProperty('GH_REPO') || 'Crebizer/menu').trim();

const TG_HOST = 'https://' + 'api.' + 'telegram.org';
const GEMINI_HOST = 'https://' + 'generativelanguage.' + 'googleapis.com';
const GH_HOST = 'https://' + 'api.' + 'github.com';

function doPost(e) {
  const update = JSON.parse(e.postData.contents);

  if (update.callback_query) {
    const cq = update.callback_query;
    if (String(cq.message.chat.id) !== ALLOWED_CHAT_ID) return;

    const [action, restId, dateStr] = cq.data.split(':');
    if (action === 'publish') {
      const parsed = parseMenuText(cq.message.text);
      updateGitHubJson(dateStr, restId, parsed);
      answerCallback(cq.id, '✅ 웹페이지에 즉시 게시되었습니다!');
      editMessage(cq.message.chat.id, cq.message.message_id, cq.message.text + '\n\n✅ [게시 완료]');
    }
    return;
  }

  const msg = update.message;
  if (!msg || String(msg.chat.id) !== ALLOWED_CHAT_ID) return;

  if (msg.reply_to_message && msg.text) {
    const origText = msg.reply_to_message.text || '';
    const dateMatch = origText.match(/\((\d{4}-\d{2}-\d{2})\)/);
    const dateStr = dateMatch ? dateMatch[1] : getTodayKST();

    let restId = 'sinpung';
    if (origText.includes('[매일식당]')) restId = 'maeil';
    else if (origText.includes('[푸드웰고시식당]')) restId = 'foodwell';

    const parsed = parseMenuText(msg.text);
    updateGitHubJson(dateStr, restId, parsed);
    sendTelegram(msg.chat.id, `✅ [${restId}] 수정된 내용으로 ${dateStr} 웹페이지에 게시 완료!`);
    return;
  }

  if (msg.photo) {
    const fileId = msg.photo[msg.photo.length - 1].file_id;
    const ocrText = runGeminiOcrFromTelegramFile(fileId);
    const today = getTodayKST();
    const reviewText = `📌 [신풍고시식당] (${today})\n\n${ocrText}`;

    sendTelegram(msg.chat.id, reviewText, {
      inline_keyboard: [[
        { text: '✅ 그대로 게시', callback_data: `publish:sinpung:${today}` }
      ]]
    });
  }
}

function runGeminiOcrFromTelegramFile(fileId) {
  const fileInfo = JSON.parse(UrlFetchApp.fetch(`${TG_HOST}/bot${TG_TOKEN}/getFile?file_id=${fileId}`).getContentText());
  const filePath = fileInfo.result.file_path;
  const imgBlob = UrlFetchApp.fetch(`${TG_HOST}/file/bot${TG_TOKEN}/${filePath}`).getBlob();
  const b64 = Utilities.base64Encode(imgBlob.getBytes());

  const prompt = "이 이미지는 신풍고시식당의 오늘 식단표입니다. 사진 속 점심, 저녁 메뉴 이름만 정확하게 텍스트로 추출해서 반드시 아래 형식 그대로만 출력하세요. 다른 설명은 쓰지 마세요.\n\n[점심]\n메뉴1\n메뉴2\n...\n\n[저녁]\n메뉴1\n메뉴2\n...";
  const payload = {
    contents: [{
      parts: [
        { text: prompt },
        { inline_data: { mime_type: 'image/jpeg', data: b64 } }
      ]
    }]
  };

  const res = JSON.parse(UrlFetchApp.fetch(
    `${GEMINI_HOST}/v1beta/models/gemini-2.5-flash:generateContent?key=${GEMINI_KEY}`,
    { method: 'post', contentType: 'application/json', payload: JSON.stringify(payload) }
  ).getContentText());

  return res.candidates[0].content.parts[0].text.trim();
}

function parseMenuText(text) {
  const lunchMatch = text.match(/\[점심\]([\s\S]*?)(?=\[저녁\]|$)/);
  const dinnerMatch = text.match(/\[저녁\]([\s\S]*?)(?=\n\n✅|$)/);
  return {
    lunch: lunchMatch ? lunchMatch[1].trim() : '',
    dinner: dinnerMatch ? dinnerMatch[1].trim() : '',
    updated_at: Utilities.formatDate(new Date(), 'Asia/Seoul', 'HH:mm')
  };
}

function updateGitHubJson(dateStr, restId, menuObj) {
  const apiUrl = `${GH_HOST}/repos/${GH_REPO}/contents/data/${dateStr}.json`;
  const headers = { Authorization: `token ${GH_TOKEN}`, Accept: 'application/vnd.github.v3+json' };

  let currentData = {};
  let sha = null;

  const getRes = UrlFetchApp.fetch(apiUrl, { headers, muteHttpExceptions: true });
  if (getRes.getResponseCode() === 200) {
    const json = JSON.parse(getRes.getContentText());
    sha = json.sha;
    currentData = JSON.parse(Utilities.newBlob(Utilities.base64Decode(json.content)).getDataAsString());
  }

  currentData[restId] = menuObj;
  const newContentB64 = Utilities.base64Encode(Utilities.newBlob(JSON.stringify(currentData, null, 2)).getBytes());

  const putPayload = {
    message: `Update ${restId} menu for ${dateStr}`,
    content: newContentB64
  };
  if (sha) putPayload.sha = sha;

  UrlFetchApp.fetch(apiUrl, {
    method: 'put',
    headers,
    contentType: 'application/json',
    payload: JSON.stringify(putPayload)
  });
}

function getTodayKST() {
  return Utilities.formatDate(new Date(), 'Asia/Seoul', 'yyyy-MM-dd');
}

function sendTelegram(chatId, text, replyMarkup) {
  const payload = { chat_id: chatId, text: text };
  if (replyMarkup) payload.reply_markup = replyMarkup;
  UrlFetchApp.fetch(`${TG_HOST}/bot${TG_TOKEN}/sendMessage`, {
    method: 'post', contentType: 'application/json', payload: JSON.stringify(payload)
  });
}

function answerCallback(callbackId, text) {
  UrlFetchApp.fetch(`${TG_HOST}/bot${TG_TOKEN}/answerCallbackQuery`, {
    method: 'post', contentType: 'application/json', payload: JSON.stringify({ callback_query_id: callbackId, text })
  });
}

function editMessage(chatId, messageId, text) {
  UrlFetchApp.fetch(`${TG_HOST}/bot${TG_TOKEN}/editMessageText`, {
    method: 'post', contentType: 'application/json', payload: JSON.stringify({ chat_id: chatId, message_id: messageId, text })
  });
}

function setWebhook() {
  const webAppUrl = "여기에_배포된_Apps_Script_웹앱_URL_입력";
  const res = UrlFetchApp.fetch(`${TG_HOST}/bot${TG_TOKEN}/setWebhook?url=${webAppUrl}`);
  Logger.log(res.getContentText());
}
