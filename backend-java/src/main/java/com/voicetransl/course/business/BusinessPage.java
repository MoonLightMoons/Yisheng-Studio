package com.voicetransl.course.business;

import static com.voicetransl.course.business.BusinessSupport.invalid;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.core.mapper.BaseMapper;

import java.time.LocalDate;
import java.time.LocalTime;
import java.util.List;

/** Shared SQL pagination and predicates for the owner-scoped business lists. */
final class BusinessPage {
    private static final LocalDate MIN_DATE = LocalDate.of(1000, 1, 1);
    private static final LocalDate MAX_DATE = LocalDate.of(9999, 12, 31);
    private static final LocalTime END_OF_DAY = LocalTime.of(23, 59, 59, 999_999_000);

    private BusinessPage() {}

    static void validate(int limit, int offset) {
        if (limit < 1 || limit > 200 || offset < 0) {
            throw invalid("分页参数无效");
        }
    }

    static <T> BusinessDtos.Page<T> select(
            BaseMapper<T> mapper, QueryWrapper<T> query, int limit, int offset) {
        validate(limit, offset);
        long total = mapper.selectCount(query);
        if (offset >= total) {
            return new BusinessDtos.Page<>(List.of(), total, limit, offset);
        }
        // QueryWrapper exposes bound values under ew.paramNameValuePairs in MyBatis.
        query.getParamNameValuePairs().put("pageLimit", limit);
        query.getParamNameValuePairs().put("pageOffset", offset);
        query.orderByDesc("created_at", "id")
                .last(
                        "LIMIT #{ew.paramNameValuePairs.pageLimit} OFFSET"
                                + " #{ew.paramNameValuePairs.pageOffset}");
        return new BusinessDtos.Page<>(mapper.selectList(query), total, limit, offset);
    }

    static void createdBetween(QueryWrapper<?> query, LocalDate from, LocalDate to) {
        if ((from != null && (from.isBefore(MIN_DATE) || from.isAfter(MAX_DATE)))
                || (to != null && (to.isBefore(MIN_DATE) || to.isAfter(MAX_DATE)))
                || (from != null && to != null && from.isAfter(to))) {
            throw invalid("创建日期范围无效");
        }
        if (from != null) {
            query.ge("created_at", from.atStartOfDay());
        }
        if (to != null) {
            query.le("created_at", to.atTime(END_OF_DAY));
        }
    }

    /** Converts a literal substring to a LIKE pattern using an explicit escape character. */
    static String contains(String value, int maxLength) {
        String term = filter(value, maxLength);
        if (term == null) {
            return null;
        }
        return "%" + term.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%";
    }

    static String filter(String value, int maxLength) {
        if (value == null || value.isBlank()) {
            return null;
        }
        String term = value.strip();
        if (term.length() > maxLength || term.chars().anyMatch(Character::isISOControl)) {
            throw invalid("列表筛选参数无效");
        }
        return term;
    }
}
