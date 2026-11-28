/**
 * 纯前端 QR 码生成器：byte 模式、纠错等级 M、Reed-Solomon 纠错、
 * 8 种掩码按罚分择优，输出内联 SVG 字符串。算法结构参考 Nayuki qrcodegen（MIT）。
 * 无任何外部依赖，仅支持本机分享链接这类中等长度文本（自动选最小版本 1–40）。
 */

/* ---------------- QR 规格常量（纠错等级 M） ---------------- */

const ECC_CODEWORDS_PER_BLOCK = [
  -1, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26,
  26, 26, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 30,
];
const NUM_ERROR_CORRECTION_BLOCKS = [
  -1, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14,
  16, 17, 17, 18, 20, 21, 23, 25, 26, 28, 29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49,
];
// 等级 M 的格式信息两位标识
const ECL_FORMAT_BITS = 0;

const PENALTY_N1 = 3;
const PENALTY_N2 = 3;
const PENALTY_N3 = 40;
const PENALTY_N4 = 10;

function getBit(value, index) {
  return ((value >>> index) & 1) !== 0;
}

function getNumRawDataModules(version) {
  let result = (16 * version + 128) * version + 64;
  if (version >= 2) {
    const numAlign = Math.floor(version / 7) + 2;
    result -= (25 * numAlign - 10) * numAlign - 55;
    if (version >= 7) {
      result -= 36;
    }
  }
  return result;
}

function getNumDataCodewords(version) {
  return (
    Math.floor(getNumRawDataModules(version) / 8) -
    ECC_CODEWORDS_PER_BLOCK[version] * NUM_ERROR_CORRECTION_BLOCKS[version]
  );
}

function getAlignmentPatternPositions(version, size) {
  if (version === 1) {
    return [];
  }
  const numAlign = Math.floor(version / 7) + 2;
  const step =
    version === 32
      ? 26
      : Math.floor((version * 4 + numAlign * 2 + 1) / (numAlign * 2 - 2)) * 2;
  const result = [6];
  for (let pos = size - 7; result.length < numAlign; pos -= step) {
    result.splice(1, 0, pos);
  }
  return result;
}

/* ---------------- 位流与 Reed-Solomon ---------------- */

function appendBits(buffer, value, length) {
  for (let i = length - 1; i >= 0; i -= 1) {
    buffer.push((value >>> i) & 1);
  }
}

function reedSolomonMultiply(x, y) {
  let z = 0;
  for (let i = 7; i >= 0; i -= 1) {
    z = (z << 1) ^ ((z >>> 7) * 0x11d);
    z ^= ((y >>> i) & 1) * x;
  }
  return z;
}

function reedSolomonComputeDivisor(degree) {
  const result = new Array(degree - 1).fill(0).concat([1]);
  let root = 1;
  for (let i = 0; i < degree; i += 1) {
    for (let j = 0; j < result.length; j += 1) {
      result[j] = reedSolomonMultiply(result[j], root);
      if (j + 1 < result.length) {
        result[j] ^= result[j + 1];
      }
    }
    root = reedSolomonMultiply(root, 0x02);
  }
  return result;
}

function reedSolomonComputeRemainder(data, divisor) {
  const result = divisor.map(() => 0);
  data.forEach((byte) => {
    const factor = byte ^ result.shift();
    result.push(0);
    divisor.forEach((coef, index) => {
      result[index] ^= reedSolomonMultiply(coef, factor);
    });
  });
  return result;
}

/* ---------------- 数据编码与纠错分块 ---------------- */

function encodeData(text) {
  const bytes = Array.from(new TextEncoder().encode(text));
  let version = 0;
  let capacityBits = 0;
  for (let candidate = 1; candidate <= 40; candidate += 1) {
    const used = 4 + (candidate <= 9 ? 8 : 16) + bytes.length * 8;
    const capacity = getNumDataCodewords(candidate) * 8;
    if (used <= capacity) {
      version = candidate;
      capacityBits = capacity;
      break;
    }
  }
  if (!version) {
    throw new Error("文本过长，无法生成二维码");
  }

  const buffer = [];
  appendBits(buffer, 4, 4); // byte 模式标识 0100
  appendBits(buffer, bytes.length, version <= 9 ? 8 : 16);
  bytes.forEach((byte) => appendBits(buffer, byte, 8));
  appendBits(buffer, 0, Math.min(4, capacityBits - buffer.length));
  appendBits(buffer, 0, (8 - (buffer.length % 8)) % 8);
  for (let pad = 0xec; buffer.length < capacityBits; pad ^= 0xec ^ 0x11) {
    appendBits(buffer, pad, 8);
  }

  const data = [];
  for (let i = 0; i < buffer.length; i += 8) {
    let byte = 0;
    for (let j = 0; j < 8; j += 1) {
      byte = (byte << 1) | buffer[i + j];
    }
    data.push(byte);
  }

  const numBlocks = NUM_ERROR_CORRECTION_BLOCKS[version];
  const blockEccLen = ECC_CODEWORDS_PER_BLOCK[version];
  const rawCodewords = Math.floor(getNumRawDataModules(version) / 8);
  const numShortBlocks = numBlocks - (rawCodewords % numBlocks);
  const shortBlockLen = Math.floor(rawCodewords / numBlocks);
  const divisor = reedSolomonComputeDivisor(blockEccLen);

  const blocks = [];
  for (let i = 0, k = 0; i < numBlocks; i += 1) {
    const dataPart = data.slice(
      k,
      k + shortBlockLen - blockEccLen + (i < numShortBlocks ? 0 : 1),
    );
    k += dataPart.length;
    const ecc = reedSolomonComputeRemainder(dataPart, divisor);
    if (i < numShortBlocks) {
      dataPart.push(0);
    }
    blocks.push(dataPart.concat(ecc));
  }

  const codewords = [];
  for (let i = 0; i < blocks[0].length; i += 1) {
    for (let j = 0; j < blocks.length; j += 1) {
      if (i !== shortBlockLen - blockEccLen || j >= numShortBlocks) {
        codewords.push(blocks[j][i]);
      }
    }
  }
  return { version, codewords };
}

/* ---------------- 矩阵绘制 ---------------- */

function createMatrix(size) {
  return Array.from({ length: size }, () => new Array(size).fill(false));
}

function drawQr(codewords, version) {
  const size = version * 4 + 17;
  const modules = createMatrix(size);
  const isFunction = createMatrix(size);

  const setFunctionModule = (x, y, isDark) => {
    modules[y][x] = isDark;
    isFunction[y][x] = true;
  };

  const drawFinderPattern = (cx, cy) => {
    for (let dy = -4; dy <= 4; dy += 1) {
      for (let dx = -4; dx <= 4; dx += 1) {
        const dist = Math.max(Math.abs(dx), Math.abs(dy));
        const x = cx + dx;
        const y = cy + dy;
        if (x >= 0 && x < size && y >= 0 && y < size) {
          setFunctionModule(x, y, dist !== 2 && dist !== 4);
        }
      }
    }
  };

  const drawAlignmentPattern = (cx, cy) => {
    for (let dy = -2; dy <= 2; dy += 1) {
      for (let dx = -2; dx <= 2; dx += 1) {
        setFunctionModule(cx + dx, cy + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
      }
    }
  };

  const drawFormatBits = (mask) => {
    const data = (ECL_FORMAT_BITS << 3) | mask;
    let rem = data;
    for (let i = 0; i < 10; i += 1) {
      rem = (rem << 1) ^ ((rem >>> 9) * 0x537);
    }
    const bits = ((data << 10) | rem) ^ 0x5412;
    for (let i = 0; i <= 5; i += 1) {
      setFunctionModule(8, i, getBit(bits, i));
    }
    setFunctionModule(8, 7, getBit(bits, 6));
    setFunctionModule(8, 8, getBit(bits, 7));
    setFunctionModule(7, 8, getBit(bits, 8));
    for (let i = 9; i < 15; i += 1) {
      setFunctionModule(14 - i, 8, getBit(bits, i));
    }
    for (let i = 0; i < 8; i += 1) {
      setFunctionModule(size - 1 - i, 8, getBit(bits, i));
    }
    for (let i = 8; i < 15; i += 1) {
      setFunctionModule(8, size - 15 + i, getBit(bits, i));
    }
    setFunctionModule(8, size - 8, true);
  };

  const drawVersion = () => {
    if (version < 7) {
      return;
    }
    let rem = version;
    for (let i = 0; i < 12; i += 1) {
      rem = (rem << 1) ^ ((rem >>> 11) * 0x1f25);
    }
    const bits = (version << 12) | rem;
    for (let i = 0; i < 18; i += 1) {
      const bit = getBit(bits, i);
      const a = size - 11 + (i % 3);
      const b = Math.floor(i / 3);
      setFunctionModule(a, b, bit);
      setFunctionModule(b, a, bit);
    }
  };

  // 功能图形：时序线、定位、校正、格式与版本信息
  for (let i = 0; i < size; i += 1) {
    setFunctionModule(6, i, i % 2 === 0);
    setFunctionModule(i, 6, i % 2 === 0);
  }
  drawFinderPattern(3, 3);
  drawFinderPattern(size - 4, 3);
  drawFinderPattern(3, size - 4);
  const alignPos = getAlignmentPatternPositions(version, size);
  const numAlign = alignPos.length;
  for (let i = 0; i < numAlign; i += 1) {
    for (let j = 0; j < numAlign; j += 1) {
      if (
        !(
          (i === 0 && j === 0) ||
          (i === 0 && j === numAlign - 1) ||
          (i === numAlign - 1 && j === 0)
        )
      ) {
        drawAlignmentPattern(alignPos[i], alignPos[j]);
      }
    }
  }
  drawFormatBits(0);
  drawVersion();

  // 数据位按 Z 字形填入
  let bitIndex = 0;
  for (let right = size - 1; right >= 1; right -= 2) {
    if (right === 6) {
      right = 5;
    }
    for (let vert = 0; vert < size; vert += 1) {
      for (let j = 0; j < 2; j += 1) {
        const x = right - j;
        const upward = ((right + 1) & 2) === 0;
        const y = upward ? size - 1 - vert : vert;
        if (!isFunction[y][x] && bitIndex < codewords.length * 8) {
          modules[y][x] = getBit(codewords[bitIndex >>> 3], 7 - (bitIndex & 7));
          bitIndex += 1;
        }
      }
    }
  }

  const applyMask = (mask) => {
    for (let y = 0; y < size; y += 1) {
      for (let x = 0; x < size; x += 1) {
        if (isFunction[y][x]) {
          continue;
        }
        let invert = false;
        switch (mask) {
          case 0: invert = (x + y) % 2 === 0; break;
          case 1: invert = y % 2 === 0; break;
          case 2: invert = x % 3 === 0; break;
          case 3: invert = (x + y) % 3 === 0; break;
          case 4: invert = (Math.floor(x / 3) + Math.floor(y / 2)) % 2 === 0; break;
          case 5: invert = ((x * y) % 2) + ((x * y) % 3) === 0; break;
          case 6: invert = (((x * y) % 2) + ((x * y) % 3)) % 2 === 0; break;
          case 7: invert = (((x + y) % 2) + ((x * y) % 3)) % 2 === 0; break;
          default: break;
        }
        if (invert) {
          modules[y][x] = !modules[y][x];
        }
      }
    }
  };

  /* ---- 掩码罚分（Nayuki 实现移植） ---- */

  const finderPenaltyAddHistory = (runLength, history) => {
    let length = runLength;
    if (history[0] === 0) {
      length += size; // 起始白边
    }
    history.pop();
    history.unshift(length);
  };

  const finderPenaltyCountPatterns = (history) => {
    const n = history[1];
    const core =
      n > 0 &&
      history[2] === n &&
      history[3] === n * 3 &&
      history[4] === n &&
      history[5] === n;
    return (
      (core && history[0] >= n * 4 && history[6] >= n ? 1 : 0) +
      (core && history[6] >= n * 4 && history[0] >= n ? 1 : 0)
    );
  };

  const finderPenaltyTerminateAndCount = (runColor, runLength, history) => {
    let length = runLength;
    if (runColor) {
      finderPenaltyAddHistory(length, history);
      length = 0;
    }
    length += size; // 末尾白边
    finderPenaltyAddHistory(length, history);
    return finderPenaltyCountPatterns(history);
  };

  const getPenaltyScore = () => {
    let result = 0;
    // 行 / 列同色连跑与类定位图形
    for (let y = 0; y < size; y += 1) {
      let runColor = false;
      let runLength = 0;
      const history = [0, 0, 0, 0, 0, 0, 0];
      for (let x = 0; x < size; x += 1) {
        if (modules[y][x] === runColor) {
          runLength += 1;
          if (runLength === 5) {
            result += PENALTY_N1;
          } else if (runLength > 5) {
            result += 1;
          }
        } else {
          finderPenaltyAddHistory(runLength, history);
          if (!runColor) {
            result += finderPenaltyCountPatterns(history) * PENALTY_N3;
          }
          runColor = modules[y][x];
          runLength = 1;
        }
      }
      result += finderPenaltyTerminateAndCount(runColor, runLength, history) * PENALTY_N3;
    }
    for (let x = 0; x < size; x += 1) {
      let runColor = false;
      let runLength = 0;
      const history = [0, 0, 0, 0, 0, 0, 0];
      for (let y = 0; y < size; y += 1) {
        if (modules[y][x] === runColor) {
          runLength += 1;
          if (runLength === 5) {
            result += PENALTY_N1;
          } else if (runLength > 5) {
            result += 1;
          }
        } else {
          finderPenaltyAddHistory(runLength, history);
          if (!runColor) {
            result += finderPenaltyCountPatterns(history) * PENALTY_N3;
          }
          runColor = modules[y][x];
          runLength = 1;
        }
      }
      result += finderPenaltyTerminateAndCount(runColor, runLength, history) * PENALTY_N3;
    }
    // 2×2 同色块
    for (let y = 0; y < size - 1; y += 1) {
      for (let x = 0; x < size - 1; x += 1) {
        const color = modules[y][x];
        if (
          color === modules[y][x + 1] &&
          color === modules[y + 1][x] &&
          color === modules[y + 1][x + 1]
        ) {
          result += PENALTY_N2;
        }
      }
    }
    // 黑白比例均衡
    let dark = 0;
    for (let y = 0; y < size; y += 1) {
      for (let x = 0; x < size; x += 1) {
        if (modules[y][x]) {
          dark += 1;
        }
      }
    }
    const total = size * size;
    const k = Math.ceil(Math.abs(dark * 20 - total * 10) / total) - 1;
    result += Math.max(0, k) * PENALTY_N4;
    return result;
  };

  // 尝试全部 8 种掩码，保留罚分最低者
  let minPenalty = Infinity;
  let bestMask = 0;
  for (let mask = 0; mask < 8; mask += 1) {
    applyMask(mask);
    drawFormatBits(mask);
    const penalty = getPenaltyScore();
    if (penalty < minPenalty) {
      minPenalty = penalty;
      bestMask = mask;
    }
    applyMask(mask); // XOR 撤销本次掩码
  }
  applyMask(bestMask);
  drawFormatBits(bestMask);
  return modules;
}

/**
 * 生成 QR 码 SVG。text 为内容，size 为 SVG 像素宽高。
 * 返回可直接插入 innerHTML 的 <svg> 字符串。
 */
export function toSvg(text, size = 180) {
  const { version, codewords } = encodeData(String(text ?? ""));
  const modules = drawQr(codewords, version);
  const count = modules.length;
  const border = 4;
  const viewSize = count + border * 2;
  let path = "";
  for (let y = 0; y < count; y += 1) {
    for (let x = 0; x < count; x += 1) {
      if (modules[y][x]) {
        path += `M${x + border},${y + border}h1v1h-1z`;
      }
    }
  }
  return (
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${viewSize} ${viewSize}" ` +
    `width="${size}" height="${size}" role="img" aria-label="二维码" shape-rendering="crispEdges">` +
    `<rect width="${viewSize}" height="${viewSize}" fill="#ffffff"/>` +
    `<path d="${path}" fill="#000000"/></svg>`
  );
}
