import logging
from filters.base_filter import BaseFilter
from utils.text_replacements import apply_replacements

logger = logging.getLogger(__name__)

class ReplaceFilter(BaseFilter):
    """
    替换过滤器，根据规则替换消息文本
    """
    
    async def _process(self, context):
        """
        处理消息文本替换
        
        Args:
            context: 消息上下文
            
        Returns:
            bool: 是否继续处理
        """
        rule = context.rule
        message_text = context.message_text

        #打印context的所有属性
        # logger.info(f"ReplaceFilter处理消息前，context: {context.__dict__}")
        # 如果不需要替换，直接返回
        if not rule.is_replace or not message_text:
            return True
        
        try:
            message_text, steps, errors = apply_replacements(
                message_text, rule,
                skip_website_footer=getattr(rule, 'enable_link_button', False)
                and getattr(getattr(rule, 'handle_mode', None), 'value', None) != 'EDIT')
            for step in steps:
                if step['changed']:
                    logger.info('规则 %s: %s，匹配 %s 次，表达式: %s', rule.id,
                                step['name'], step['matches'], step['pattern'])
            for error in errors:
                logger.error('规则 %s: %s', rule.id, error)
            context.errors.extend(errors)
            
            # 更新上下文中的消息文本
            context.message_text = message_text
            context.check_message_text = message_text
            
            return True
        except Exception as e:
            logger.error(f'应用替换规则时出错: {str(e)}')
            context.errors.append(f"替换规则错误: {str(e)}")
            return True  # 即使替换出错，仍然继续处理 
        finally:
            # logger.info(f"ReplaceFilter处理消息后，context: {context.__dict__}")
            pass
