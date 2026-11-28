const STATUS_LABELS = {
  ongoing: '进行中',
  finished: '已完成',
  expired: '已过期'
};

const VERDICT_LABELS = {
  strong_hire: '强烈推荐',
  hire: '推荐',
  hold: '待定',
  no_hire: '不推荐'
};

function pad(value) {
  return value < 10 ? '0' + value : String(value);
}

function parseDate(value) {
  if (!value) {
    return null;
  }
  if (value instanceof Date) {
    return value;
  }
  const text = String(value);
  const matched = text.match(/^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?/);
  if (matched) {
    return new Date(
      Number(matched[1]),
      Number(matched[2]) - 1,
      Number(matched[3]),
      Number(matched[4]),
      Number(matched[5]),
      matched[6] ? Number(matched[6]) : 0
    );
  }
  const date = new Date(text);
  return isNaN(date.getTime()) ? null : date;
}

function formatDate(value) {
  const date = parseDate(value);
  if (!date) {
    return '—';
  }
  return (
    date.getFullYear() + '-' + pad(date.getMonth() + 1) + '-' + pad(date.getDate()) +
    ' ' + pad(date.getHours()) + ':' + pad(date.getMinutes())
  );
}

function formatDay(value) {
  const date = parseDate(value);
  if (!date) {
    return '—';
  }
  return date.getFullYear() + '-' + pad(date.getMonth() + 1) + '-' + pad(date.getDate());
}

function scoreLevel(score) {
  if (score === null || score === undefined || score === '') {
    return { label: '待评分', tone: 'weak' };
  }
  const number = Number(score);
  if (!isFinite(number)) {
    return { label: '待评分', tone: 'weak' };
  }
  if (number >= 85) {
    return { label: '优秀', tone: 'excellent' };
  }
  if (number >= 70) {
    return { label: '良好', tone: 'good' };
  }
  if (number >= 60) {
    return { label: '合格', tone: 'pass' };
  }
  return { label: '待提升', tone: 'weak' };
}

function statusLabel(status) {
  return STATUS_LABELS[status] || status || '—';
}

function verdictLabel(code, label) {
  return label || VERDICT_LABELS[code] || code || '—';
}

function maskPhone(phone) {
  if (!phone) {
    return '未绑定';
  }
  const text = String(phone);
  if (text.length < 7) {
    return text;
  }
  return text.slice(0, 3) + '****' + text.slice(-4);
}

function greeting() {
  const hour = new Date().getHours();
  if (hour < 6) {
    return '夜深了';
  }
  if (hour < 12) {
    return '早上好';
  }
  if (hour < 18) {
    return '下午好';
  }
  return '晚上好';
}

function displayName(user) {
  if (!user) {
    return '同学';
  }
  return user.nickname || user.username || '同学';
}

module.exports = {
  formatDate: formatDate,
  formatDay: formatDay,
  scoreLevel: scoreLevel,
  statusLabel: statusLabel,
  verdictLabel: verdictLabel,
  maskPhone: maskPhone,
  greeting: greeting,
  displayName: displayName
};
